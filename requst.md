在 `Discord-py-bot-K` 專案中新增「LaTeX 數學公式轉圖片渲染」功能，並

完成 `Cog_latex.py` ，讓使用者在 Discord 透過指令（以及可選的自動偵測）輸入 LaTeX 語法（包含矩陣、積分、分式等）時，機器人能於記憶體中將公式渲染為高解析度、符合 Discord 深色主題的 PNG 圖片並回覆。

### 2. 專案結構與環境要求

- **檢查現有結構**：先掃描專案根目錄與 `cogs/`（或現有 Cog 存放目錄）的命名慣例、Bot 初始化載入 Cog 的方式，以及 `requirements.txt`。
- **更新依賴**：若 `requirements.txt` 尚未包含 `matplotlib`，請將其加入（僅使用 `matplotlib` 內建的 `mathtext` 引擎，不依賴外部系統級 TeX Live / MiKTeX 發行版）。
- **新增模組**：依照現有 Cog 命名規範建立新檔案（例如 `cogs/cog_math.py`），並確保主程式啟動時會自動或手動載入該 Cog。

### 3. 核心技術規格

- **無頭模式與記憶體管理**：
  - 檔案頂部必須設定 `matplotlib.use("Agg")` 避免 GUI 視窗或執行緒衝突。
  - 渲染輸出必須完全在記憶體中使用 `io.BytesIO` 處理，**嚴禁**在本地硬碟寫入任何 `.png` 暫存檔。
  - 每次渲染完成後必須在 `finally` 區塊中明確呼叫 `plt.close(fig)` 釋放記憶體，防止長期運行產生 Memory Leak。
- **非阻塞執行**：
  - `matplotlib` 繪圖為 CPU 密集型同步操作，必須透過 `await asyncio.to_thread(...)` 執行，不可阻塞 `discord.py` 的 asyncio Event Loop。
- **視覺樣式與動態裁切**：
  - 背景色設為 Discord 深色主題底色 `#313338`，文字顏色設為 `#F2F3F5`，DPI 設為 `300`。
  - 透過 `text.get_window_extent()` 動態計算公式邊界框（Bounding Box）並加上約 `0.15` inches 的內距（padding），確保大型矩陣（如 `\begin{bmatrix} ... \end{bmatrix}`）不會被裁切。
- **輸入清理與錯誤處理**：
  - 自動去除使用者輸入前後可能附帶的 Markdown 程式碼區塊標記（如 ```` ```tex ````、```` ```latex ```` 或 ```` ``` ````）以及多餘的 `$` 符號。
  - 若 LaTeX 語法錯誤導致 `matplotlib` 拋出解析例外，應捕捉異常並以簡潔的訊息回覆提示語法錯誤，不可讓異常外溢導致指令崩潰。

### 4. 指令介面設計

- 提供前綴指令（例如 `tex`，別名 `math`、`latex`），支援多行輸入（如矩陣排版）。
- （可選）若專案中有其他 Cog 使用 `app_commands`（Slash Command），請同步檢查是否適合補上對應的 `/tex` 指令或保持風格一致。

### 5. 完成後驗證

- 確認程式碼無語法錯誤，且符合專案現有的 Coding Style 與日誌（Logging）格式。
- 執行一次基本的模組匯入與渲染函式單元測試（驗證輸入 `\begin{bmatrix} 1 & 2 \\ 3 & 4 \end{bmatrix}` 能正確回傳非空的 PNG `BytesIO` 串流）。
