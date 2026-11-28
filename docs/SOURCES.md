# 資料來源與授權範圍

本頁記錄初始來源及其授權。兩個成品目前使用的版本、下載網址與校驗碼見[來源清單](../data/sources.json)。

本專案的生成、備份、套用、重啟工具及測試採 MIT。工具源自本專案在 `.self/layered-bpmf` 的早期實驗。[MIT 授權全文](../LICENSE)

## PIME 原始碼表

上游：[EasyIME/PIME](https://github.com/EasyIME/PIME)，固定提交 `1911328aac38cc117961a1945fa578316a77f4ff`。

使用該提交的：

- `python/cinbase/json/bpmf.json`：傳統注音。
- `python/cinbase/json/thphonetic.json`：泰瑞注音。
- `python/cinbase/json/CnsPhonetic.json`：中標注音。
- `python/cinbase/tools/cintojson.py`：重現 PIME 字集分類與統計。

原始檔下載至 Git 忽略的 `data/cache/pime`，核對 SHA-256 後在本機使用。生成器從該快取載入 `cintojson.py` 計算字集統計，套用工具呼叫電腦上已安裝的 `PIMELauncher.exe`。

### 傳統注音來源記錄

傳統注音的候選與原始順位取自 PIME 所附碼表。[傳統注音原表](https://github.com/EasyIME/PIME/blob/1911328aac38cc117961a1945fa578316a77f4ff/python/cinbase/cin/bpmf.cin)

### 泰瑞注音來源記錄

上游 [thphonetic.cin](https://github.com/EasyIME/PIME/blob/1911328aac38cc117961a1945fa578316a77f4ff/python/cinbase/cin/thphonetic.cin) 檔頭標示「泰瑞注音碼表」、泰瑞科技／洪泰瑞，並記載資料來源為 CNS11643 全字庫注音 2010-04-13 版本，更新日期 2016-07-13。此檔頭未提供單獨的 MIT 授權聲明。

### 中標注音來源記錄

編製者賀師彥在原檔第 216–241 行說明採雙授權，可選用其中一種。[中標注音原檔授權段落](https://github.com/EasyIME/PIME/blob/1911328aac38cc117961a1945fa578316a77f4ff/python/cinbase/cin/CnsPhonetic.cin#L216-L241)

- **Public Domain（公眾授權）**。該段落舉例整表套用與剪貼部分表格內容。
- **CC BY-NC-ND 3.0 TW**。該段落說明將原檔作為導覽文件閱讀的用法。[Creative Commons 授權摘要](https://creativecommons.org/licenses/by-nc-nd/3.0/tw/)

中標碼表的資料來源包含 CNS11643 全字庫。數位發展部公布的注音屬性資料可依政府資料開放授權條款第 1 版改作及再散布，並須標示來源。使用全字庫資料時，來源標示為「數位發展部，CNS11643中文標準交換碼全字庫網站」。[官方資料集](https://data.gov.tw/dataset/5961) · [全字庫授權聲明](https://www.cns11643.gov.tw/pageView.jsp?ID=59&la=0)

### 生成碼表

`bpmf-541.json` 與 `bpmf-mcbopomofo.json` 均合併並重排傳統、泰瑞與中標注音。兩份成品的再散布依據取決於來源碼表的授權。傳統與泰瑞原表的改作及再散布授權待確認。

## 國家教育研究院字頻

來源：[國教院華語文語料庫文件下載頁](https://coct.naer.edu.tw/page.jsp?ID=41)的《通用詞頻表》定稿 1141208。

官方下載頁將通用詞頻表標示為 **CC BY，姓名標示**。本專案從公開表格的原始詞次欄位擷取書面、口語、新聞三類數值，再作字次投影與加權；相關估計不稱為官方發布的直接字音頻率。

原始 XLSX 與本機索引均保存在 `data/cache`，不納入 Git。下載 URL、原始檔大小及 SHA-256 見 [`data/sources.json`](../data/sources.json)。

## 教育部讀音資料

來源：教育部《國語辭典簡編本》`2014_20260929`。

- [資料下載](https://language.moe.gov.tw/001/Upload/Files/site_content/M0001/respub/dict_concised_download.html)
- [公眾授權說明](https://language.moe.gov.tw/001/Upload/Files/site_content/M0001/respub/index.html)
- [簡編本使用說明 PDF](https://language.moe.gov.tw/001/Upload/Files/site_content/M0001/respub/conciseddict_10312.pdf)

官方公眾授權為 **CC BY-ND 3.0 TW，姓名標示－禁止改作**。資料準備程序保留下載的 ZIP 與 XLSX 原始位元組，另外在本機建立讀音分析索引；原始資料、字條釋義及分析索引均由 Git 忽略，不包入本專案發布檔案。

字條中的多音順序是辭典編輯資訊，不是實際讀音使用比例；參見、通同或古代用語等文字亦不能直接解讀成冷僻程度。

## 小麥注音

小麥注音排序方案採用 McBopomofoWeb `271e4e9` 的語言模型分數。`encode_reading` 參照上游 `BopomofoSyllable.ts` 的音節編碼格式。[上游音節編碼](https://github.com/openvanilla/McBopomofoWeb/blob/271e4e9921a1fa95e44c29dbb49a0dfca8ee255d/src/Mandarin/BopomofoSyllable.ts#L607-L630)

## 固定來源與重現

`data/sources.json` 記錄固定的原始輸入、生成用索引及各版本輸出雜湊。

資料準備與生成均在本機完成。使用者可透過套用腳本使用根目錄的 `bpmf-541.json` 或 `bpmf-mcbopomofo.json`。

要重新生成並核對目前的兩份成品，從專案根目錄在 cmd 執行下列指令。

**541權重排序方案**

```cmd
python scripts\541\prepare_sources.py --download
python scripts\541\generate_bpmf.py --verify-release
```

**小麥注音排序方案**

```cmd
python scripts\mcbopomofo\generate_bpmf.py --download --verify-release
```

驗證用碼表分別寫入 `build/541/bpmf.json` 和 `build/mcbopomofo/bpmf.json`。
