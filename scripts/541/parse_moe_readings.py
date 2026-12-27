# Local parser extracted from the original experiment.
# Generated with AI assistance from Codex (GPT-6.1).
# SPDX-License-Identifier: MIT
"""Extract official MOE reading facts for local analysis; never install a table.

Original archives and workbook bytes remain unchanged. Normalized fields and
usage clues are separate from verbatim dictionary fields. No frequency values
are inferred here.
"""
from collections import Counter, defaultdict
from pathlib import Path
import hashlib
import json
import re
import sys
import zipfile
from xml.etree import ElementTree as ET

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent))
from table_sources import require_coverage

NAME = 'dict_concised_2014_20260929'
WORKBOOK = ROOT / (NAME + '.xlsx')
NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
URI = '{' + NS['m'] + '}'
SYLLABLE = re.compile(r'[˙]?[ㄅ-ㄩ]{1,3}[ˊˇˋ˙]?')
QUALIFIERS = ('又音', '語音', '讀音', '古音', '古讀', '舊讀', '變')
VARIANT_TYPES = {'1': '變', '2': '又音', '3': '語音', '4': '讀音'}
READING_HEADINGS = {'A': '字詞名', 'G': '注音一式', 'I': '變體注音',
                    'N': '釋義', 'O': '多音參見訊息'}


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def excel_text(text):
    # Excel's encoded CR is metadata, not an actual part of a word/reading.
    return re.sub(r'_x([0-9A-Fa-f]{4})_', lambda m: chr(int(m[1], 16)), text)


def extract_syllables(raw, expected_length):
    raw = excel_text(raw).strip()
    labels = [label for label in QUALIFIERS if label in raw]
    # Parenthesized annotations are kept as labels/raw, never guessed as sound.
    plain = re.sub(r'[（(][^）)]*[）)]', '', raw)
    found = SYLLABLE.findall(plain)
    residue = SYLLABLE.sub('', plain)
    usable = not residue.strip() and len(found) == expected_length
    normalized = [(s[1:] + '˙') if s.startswith('˙') else s for s in found]
    return normalized if usable else None, labels, residue


def iter_rows(path):
    # Release the XLSX on early rejection so Windows can remove the staging folder.
    with zipfile.ZipFile(path) as archive, archive.open('xl/sharedStrings.xml') as shared, \
            archive.open('xl/worksheets/sheet1.xml') as sheet:
        strings = []
        for _, element in ET.iterparse(shared, events=('end',)):
            if element.tag != URI + 'si':
                continue
            # Ignore optional phonetic-guide nodes, retaining displayed text.
            text = []
            for child in element:
                if child.tag == URI + 't':
                    text.append(child.text or '')
                elif child.tag == URI + 'r':
                    t = child.find('m:t', NS)
                    if t is not None:
                        text.append(t.text or '')
            strings.append(''.join(text))
            element.clear()
        workbook = ET.fromstring(archive.read('xl/workbook.xml'))
        sheets = [dict(s.attrib) for s in workbook.find('m:sheets', NS)]
        for _, element in ET.iterparse(sheet, events=('end',)):
            if element.tag != URI + 'row':
                continue
            row = {}
            for cell in element.findall('m:c', NS):
                col = re.match(r'[A-Z]+', cell.get('r'))[0]
                value = cell.find('m:v', NS)
                if value is not None:
                    text = value.text or ''
                    if cell.get('t') == 's':
                        text = strings[int(text)]
                    row[col] = text
                elif cell.get('t') == 'inlineStr':
                    row[col] = ''.join(t.text or '' for t in cell.findall('.//m:t', NS))
            yield int(element.get('r')), row, sheets
            element.clear()


def dump(filename, value):
    path = ROOT / filename
    path.write_text(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))+'\n', encoding='utf-8')
    return {'filename': filename, 'bytes': path.stat().st_size, 'sha256': sha(path)}


def validate_headings(headings):
    for column, name in READING_HEADINGS.items():
        actual = ''.join(excel_text(headings.get(column, '')).split())
        if actual != name:
            raise ValueError(f'教育部辭典 {column} 欄應為「{name}」，實際為「{actual}」。')


def main(*, download_url=None):
    ROOT.mkdir(parents=True, exist_ok=True)
    words = defaultdict(list)
    characters = defaultdict(list)
    headings, sheets = {}, []
    invalid = []
    flags = Counter()
    row_count = 0
    valid_variants = 0
    for number, row, sheet_meta in iter_rows(WORKBOOK):
        if number == 1:
            validate_headings(row)
            headings, sheets = row, sheet_meta
            continue
        if not headings:
            raise ValueError('教育部辭典缺少第 1 列欄名。')
        title = excel_text(row.get('A', '')).strip()
        if not title or not row.get('G', '').strip():
            if not any(value.strip() for value in row.values()):
                continue
            # Dropping one reading could make a heteronym look unambiguous.
            raise ValueError(f'教育部辭典第 {number} 列缺少字詞名或注音一式。')
        row_count += 1
        syllables, qualifiers, residue = extract_syllables(row['G'], len(title))
        definition = excel_text(row.get('N', '')).strip()
        clues = []
        if definition.startswith('→') or definition.startswith('參見'):
            clues.append('cross_reference_only')
        if re.match(r'^(?:同|通)[「『]', definition):
            clues.append('same_or_interchangeable_reference_only')
        if '通「' in definition or '通『' in definition:
            clues.append('contains_interchangeability_reference')
        if '古音' in definition or '古讀' in definition or '舊讀' in definition:
            clues.append('contains_historical_reading_note')
        record = {'source_row': number, 'entry_id': row.get('B'),
                  'heteronym_order_raw': row.get('F'), 'reading_raw': row['G'],
                  'syllables': syllables, 'reading_qualifiers': qualifiers,
                  'variant_type_raw': row.get('H', ''), 'variant_reading_raw': row.get('I', ''),
                  'pinyin_raw': row.get('J', ''), 'related_readings_raw': row.get('O', ''),
                  'usage_clues': clues}
        # A separate variant reading is an accepted alternative; it is not
        # silently selected as the unique reading of the headword.
        variant_raw = row.get('I', '').strip()
        variant = None
        if variant_raw:
            variant, variant_qualifiers, variant_residue = extract_syllables(variant_raw, len(title))
            record['variant_syllables'] = variant
            record['variant_qualifiers'] = variant_qualifiers
            record['variant_type_label'] = VARIANT_TYPES.get(row.get('H', '').strip())
            if variant is None:
                invalid.append({'source_row': number, 'title': title, 'field': 'I', 'reading_raw': variant_raw, 'residue': variant_residue})
            else:
                valid_variants += 1
        if syllables is None:
            invalid.append({'source_row': number, 'title': title, 'field': 'G', 'reading_raw': row['G'], 'residue': residue})
        words[title].append(record)
        if len(title) == 1:
            character_record = dict(record)
            character_record['definition_raw'] = row.get('N', '')
            characters[title].append(character_record)
        flags.update(clues)

    all_readings, primary_unique, all_unique = {}, {}, {}
    primary_counts = Counter()
    for title, records in words.items():
        primary = {tuple(r['syllables']) for r in records if r['syllables'] is not None}
        all_options = primary | {tuple(r['variant_syllables']) for r in records if r.get('variant_syllables') is not None}
        all_readings[title] = [list(reading) for reading in sorted(all_options)]
        # Reject any headword with an unparsed official row or variant rather
        # than making it falsely appear unambiguous by dropping that row.
        fully_parsed_primary = all(r['syllables'] is not None for r in records)
        fully_parsed_all = fully_parsed_primary and all(not r['variant_reading_raw'].strip() or r.get('variant_syllables') is not None for r in records)
        if len(primary) == 1 and fully_parsed_primary:
            primary_unique[title] = list(next(iter(primary)))
        if len(all_options) == 1 and fully_parsed_all:
            all_unique[title] = list(next(iter(all_options)))
        primary_counts[len(primary)] += 1

    # Reviewed dictionary 2014_20260929. A few unparseable readings are normal.
    require_coverage('教育部唯一讀音字詞', len(all_unique), 42_889)
    require_coverage('教育部有效單字', sum(bool(all_readings[c]) for c in characters), 6_028)
    require_coverage('教育部有效變體注音', valid_variants, 840)

    type_coverage = defaultdict(lambda: defaultdict(lambda: {'dictionary_word_type_count': 0, 'examples': []}))
    for title, reading in all_unique.items():
        if len(title) < 2:
            continue
        for character, syllable in set(zip(title, reading)):
            item = type_coverage[character][syllable]
            item['dictionary_word_type_count'] += 1
            if len(item['examples']) < 12:
                item['examples'].append(title)

    downloads = 'https://language.moe.gov.tw/001/Upload/Files/site_content/M0001/respub/'
    source = {
        'name': '教育部《國語辭典簡編本》', 'version': NAME.split('dict_concised_', 1)[-1],
        'landing_page': downloads+'dict_concised_download.html',
        'download_url': download_url or downloads+'download/'+NAME+'.zip',
        'zip_sha256': sha(WORKBOOK.with_suffix('.zip')), 'workbook_sha256': sha(WORKBOOK),
        'workbook_file': WORKBOOK.name, 'sheets': sheets, 'headings': headings,
        'license_name': '創用 CC 姓名標示-禁止改作 3.0 臺灣',
        'official_license_notice_raw': '中華民國教育部《重編國語辭典修訂本》、《國語辭典簡編本》、《國語小字典》與《成語典》相關資料採「創用CC-姓名標示-禁止改作 3.0 臺灣授權條款」釋出。本授權條款允許使用者重製、散布、傳輸著作（包括商業性利用），但不得修改該著作，使用時必須遵照「使用說明」之內容要求。',
        'reading_policy_source': 'https://dict.concised.moe.edu.tw/page.jsp?ID=51&la=1&powerMode=0',
        'not_frequency_data': True,
        'interpretation_limits': [
            'heteronym_order_raw is editorial ordering, not observed reading frequency.',
            'cross-reference, same-as, historical-wording clues are not automatic rarity labels.',
            'word-unique-readings requires one fully parsed sequence across all official variants.',
            'Primary-only uniqueness ignores alternative readings; use the all-variants index for conservative frequency allocation.',
            'Any reading-conditioned frequency later estimated from a separate word-frequency table is derived, not an official directly measured character-reading frequency.',
        ],
    }
    outputs = [
        dump('word-reading-records.json', words),
        dump('word-readings-all.json', all_readings),
        dump('word-primary-unique-readings.json', primary_unique),
        dump('word-unique-readings.json', all_unique),
        dump('character-reading-records.json', characters),
        dump('character-wordtype-coverage.json', type_coverage),
        dump('unparsed-reading-records.json', invalid),
    ]
    summary = {'physical_data_rows': row_count, 'headwords': len(words),
               'single_character_headwords': len(characters),
               'single_character_primary_reading_records': sum(len(records) for records in characters.values()),
               'headwords_by_primary_reading_count': dict(primary_counts),
               'primary_unique_headwords': len(primary_unique),
               'all_variants_unique_headwords': len(all_unique),
               'unique_multichar_words': sum(len(w)>1 for w in all_unique),
               'unparsed_fields': len(invalid), 'usage_clue_records': dict(flags)}
    manifest = {'source': source, 'summary': summary, 'outputs': outputs}
    (ROOT/'catalog-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    focus = {c: characters[c] for c in ('嗎', '見', '行', '長', '重')}
    (ROOT/'focus-reading-records.json').write_text(json.dumps(focus,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(summary,ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
