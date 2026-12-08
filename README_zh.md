# comic-spread-matching

[English](README.md)

輕量 Python 套件，透過圖片邊緣匹配辨識漫畫跨頁，並推導 RTL／LTR 閱讀方向的章內頁面配對。

需要 Python 3.11 以上，Pillow 會隨套件安裝。套件只回傳分析結果，不修改或輸出圖片。

多幀圖片檔案使用第一幀；傳入 Pillow 圖片物件時，使用目前選取的幀。

## 安裝

在虛擬環境中安裝 PyPI 上的已發布版本：

```sh
python -m pip install comic-spread-matching
```

如需從原始碼安裝，或尚未首次發布至 PyPI，請在專案目錄執行 `python -m pip install .`。

## 辨識兩頁

將以下範例路徑換成兩張圖片，依閱讀順序傳入：

```python
from comic_spread_matching import match_spread

result = match_spread("page-01.jpg", "page-02.jpg", direction="rtl")
print(result.matched)
```

`True` 表示找到吻合的接縫證據；`False` 表示未找到符合條件的跨頁。

`"rtl"` 為由右向左閱讀，`"ltr"` 為由左向右。預設使用 `"rtl"`。

## 配對一章

提供同一章的圖片，並排好閱讀順序。圖片排序與章節邊界由你決定。

```python
from comic_spread_matching import analyze_chapter

pages = ["page-01.jpg", "page-02.jpg", "page-03.jpg", "page-04.jpg"]
analysis = analyze_chapter(pages, direction="rtl")
pairing = analysis.get_pairing()
print([group.pages for group in pairing.groups])
```

每組包含從零開始的頁面索引。這是閱讀配對，不代表每組都被偵測為同一幅跨頁圖。

預設獨立判斷章首與正文；兩者都未命中時，從第 1、2 頁開始配對。

章內若有寬圖或正方形圖片，整章會回傳 `native` 分組，排列交由你的應用程式處理。

## 更多用法

- [Python API 參考文件](docs/api.md)（英文）：配對策略、輸入型別、特徵重用、批次處理與回傳欄位。
- [開發文件](docs/development.md)（英文）：editable 安裝、測試、型別檢查與效能量測。

## 授權與來源

自有程式採用 [MIT](LICENSE)。

RGB 邊緣取樣與評分改寫自 Mihon Desktop，適用 [Apache-2.0](third_party/Apache-2.0.txt)。

來源版本與修改說明見 [NOTICE](NOTICE)。
