# PIME Layered Bopomofo

為 PIME 的 ㄅ半注音提供兩種選字排序。兩版收錄相同的候選字與讀音，可直接替換碼表，無須重新安裝 PIME。

[下載一鍵套用 ZIP](https://github.com/EKE00372/PIME-Layered-Bopomofo/releases) · [使用教學](docs/使用教學.md)

## 碼表下載

| 版本 | JSON | 發布資訊 |
| --- | --- | --- |
| **541權重排序方案（預設版）** | [bpmf-541.json](bpmf-541.json) | [release-541.json](data/release-541.json) |
| 小麥注音排序方案 | [bpmf-mcbopomofo.json](bpmf-mcbopomofo.json) | [release-mcbopomofo.json](data/release-mcbopomofo.json) |

## 資料庫來源

| 資料 | 用途 | 原始來源 |
| --- | --- | --- |
| PIME 傳統、泰瑞與中標注音碼表 | 提供候選字與原始順位。 | [EasyIME/PIME](https://github.com/EasyIME/PIME) |
| 教育部《國語辭典簡編本》文字資料庫 | 提供單字、詞語及變體讀音。 | [教育部官方下載頁](https://language.moe.gov.tw/001/Upload/Files/site_content/M0001/respub/dict_concised_download.html) |
| 國家教育研究院《通用詞頻表》 | 提供書面、口語與新聞詞頻，供 541權重排序方案推算字頻。 | [國教院華語文語料庫下載頁](https://coct.naer.edu.tw/page.jsp?ID=41) |
| 國家教育研究院《解讀媒體字詞：新聞與社群媒體用語調查（112年）》附錄 1〈民國112年語料字頻表〉 | 提供新聞與網路社群字頻，供早期試算。 | [臺灣教育研究資訊網出版頁](https://teric.naer.edu.tw/wSite/ct?ctNode=645&mp=teric_b&xItem=2068770) |
| 小麥注音 McBopomofoWeb 語言模型 `WebData.ts` | 供小麥注音排序方案排列同音候選。 | [openvanilla/McBopomofoWeb](https://github.com/openvanilla/McBopomofoWeb) |

[各來源的版本、原始檔下載連結與 SHA-256](data/sources.json)

下載的原始資料和生成用索引放在 `data/cache`。[資料來源與授權範圍](docs/SOURCES.md)

## 排序規則

兩版都合併傳統、泰瑞、中標注音的候選。同一讀音依 Unicode 字元去重，排除私用區字元、無效鍵碼與多字候選。

### 541權重排序方案（預設版）

候選依傳統注音、泰瑞差集、中標差集排列。國教院詞次先換算成各類語料的每百萬字頻，再按書面 50%、口語 40%、新聞 10% 混合，搭配教育部讀音資料估計各字音的頻率範圍。

在同一來源區段內挑出跨頁配對，以每頁 9 字計算。後方候選的頻率下限須至少為前方候選上限的 2 倍，且每百萬字至少出現 1 次，並具備多字詞讀音佐證與一致的詞頻方向。抽出符合條件的候選，依頻率下限由高到低排列，再填回原本選中的位置。同頻候選沿用原順序。[完整排序規則](docs/SORTING.md)

### 小麥注音排序方案

依小麥注音語言模型中同一讀音的單字分數由高到低排列，沒有分數的字接在後面。同分與未評分的候選沿用傳統、泰瑞、中標的合併順序。

## 一鍵套用

兩份碼表與一鍵套用腳本適用於 PIME `1.3.0` 及 `2.0.0-beta4` 至 `2.0.0-beta6` 的 ㄅ半注音。

1. 安裝 PIME 時勾選「注音」組件。升級 PIME 後，請重新套用碼表。
2. 關閉 ㄅ半注音設定視窗，雙擊 `apply-bpmf.cmd`。專案根目錄預設套用 541權重排序方案。從 Release 下載的 ZIP 請先解壓，腳本會套用該包的碼表。
3. 腳本會自動選用「傳統注音」，關閉「優先以聯想字詞排序候選清單」及「中文模式下輸出字串後顯示聯想字詞」，保留其他設定。待 PIME 重啟並顯示「ㄅ半注音後台已就緒」即完成。

兩版都優先使用 PIME 內附的 Python。套用前會將原碼表及既有的 ㄅ半注音個人設定備份到同一次操作的 `backups/` 子資料夾。[自訂安裝位置](docs/使用教學.md#指定-pime-安裝位置) · [換回原本的碼表](docs/使用教學.md#換回原本的碼表)

要套用小麥注音排序方案，從專案根目錄在 cmd 執行以下指令。

```cmd
apply-bpmf.cmd --source bpmf-mcbopomofo.json
```

## 自行生成新版碼表

生成、比較與打包需要[完整專案](docs/使用教學.md#準備完整專案)。Release 的方案 ZIP 不含生成工具。

- [指定來源版本並生成碼表](docs/使用教學.md#指定來源版本並生成碼表)時，腳本會更新兩份 JSON、發布資訊及校驗碼，並生成各方案的新舊差異報告。未指定的來源沿用[固定版本](data/sources.json)。
- [核對固定版本的成品](docs/SOURCES.md#固定來源與重現)時，驗證用碼表寫入 `build/`，根目錄的碼表保持不變。

### 單獨比較兩份碼表

[比較兩份碼表](docs/使用教學.md#比較兩份碼表)可離線查看指定字音的順位與頁碼變動，不會修改碼表。

## 打包發布

提交更新，再推送以 `v` 開頭的版本標籤，例如 `v1.0`。GitHub Actions 會核對兩份成品並建立包含兩個 ZIP 的 Release 草稿。確認後可從 GitHub Releases 發布。

[在本機打包兩個方案](docs/使用教學.md#打包兩個方案)會將兩個 ZIP 寫入 `build/releases/`。

## 授權

本專案的工具及測試採 MIT。兩份 JSON 的再散布依據取決於各原始碼表的授權。[MIT 授權全文](LICENSE) · [資料來源與授權範圍](docs/SOURCES.md)
