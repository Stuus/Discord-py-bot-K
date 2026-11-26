# CogVoice 語音模組運作流程說明書

本文件詳細說明 Kuroshio Discord Bot (`Discord-py-bot-K`) 中語音接收與錄音模組 [Cogs/cog_voice.py](file:///E:/Project/Discord-py-bot-K/Cogs/cog_voice.py) 的架構設計、執行時序、音訊處理管道及 Discord DAVE 端到端加密（E2EE）相容機制。

---

## 1. 模組簡介與定位

[Cogs/cog_voice.py](file:///E:/Project/Discord-py-bot-K/Cogs/cog_voice.py) 負責提供 Discord 語音頻道相關之 Application Commands（Slash Commands），包含：
1. `/join`：使機器人加入指定語音頻道（使用 `VoiceRecvClient` 協定）。
2. `/leave`：使機器人主動退出語音頻道。
3. `/record`：在語音頻道進行即時錄音，支援 WAV / MP3 格式輸出，具備靜音填補、發言統計及大小限制自動壓縮轉碼功能。

本模組基於 [`discord-ext-voice-recv`](https://github.com/imayhaveborkedit/discord-ext-voice-recv) 擴充庫，並針對 Discord 於 2024 年底至 2025 年強制推行的 **DAVE 協議（End-to-End Encryption / E2EE）** 實作了底層解密修補，解決了 [Issue #53](https://github.com/imayhaveborkedit/discord-ext-voice-recv/issues/53) 所回報的音訊亂碼問題。

---

## 2. 系統循序圖 (Sequence Diagram)

```mermaid
sequenceDiagram
    autonumber
    actor User as 使用者 (Discord Client)
    participant Cmd as /record 指令處理器
    participant VC as VoiceRecvClient
    participant Patch as DAVE E2EE 補丁層
    participant Sink as StatsSink (AudioSink)
    participant FFmpeg as tools/ffmpeg.exe

    User->>Cmd: 輸入 /record (file_types, time)
    Cmd->>Cmd: 檢查使用者語音狀態 & 檢查 Bot 是否已在錄音
    Cmd->>VC: 連線語音頻道 (cls=voice_recv.VoiceRecvClient)
    Cmd->>VC: 設定 dave_session.set_passthrough_mode(True, 10)
    Cmd-->>User: 即時回應「開始錄音」訊息 (防止 3 秒 Interaction Timeout)
    Cmd->>VC: vc.listen(sink=s_sink)
    
    loop 錄音進行中 (asyncio.sleep 倒數)
        VC->>Patch: 接收加密語音封包 (RTP Packet)
        Patch->>Patch: dave_session.decrypt() 將 DAVE 密文解密為 Opus
        Patch->>Patch: Opus Decoder 將 Opus 音訊解碼為 PCM
        Patch->>Sink: write(user, data)
        Sink->>Sink: 累計發言統計 (封包數、Byte 數)
        Sink->>Sink: 依據 RTP Timestamp 填補遺失的靜音幀 (DummyData)
        Sink->>Sink: 寫入 assets/tmp/*.wav
    end

    Cmd->>VC: vc.stop_listening()
    Sink->>Cmd: cleanup_event.set() (確認 wave 檔案關閉且 Flush 完成)
    
    alt 使用者選擇 MP3 或 WAV 檔案大於 24MB
        Cmd->>FFmpeg: 啟動 FFmpeg 轉碼為 192k MP3
        Cmd-->>User: 上傳 MP3 檔案 + 發言統計報表
    else 選擇 WAV 且未超過容量上限
        Cmd-->>User: 上傳 WAV 檔案 + 發言統計報表
    end

    Cmd->>Cmd: finally 區塊自動刪除 assets/tmp/ 暫存檔
```

---

## 3. 詳細運作流程分析

### 3.1 模組啟動與安全修補（Initialization & Hot-patching）

當 Bot 啟動時，會執行以下初始準備：
1. **外部依賴宣告**：
   定義 `__dependencies__`，包含 `tools/ffmpeg.exe` 與 `libopus/libopus-0.x64.dll`，供 [main.py](file:///E:/Project/Discord-py-bot-K/main.py) 的依賴檢查器檢驗檔案是否存在。
2. **Opus 庫動態載入**：
   在 `setup()` 函式中自動搜尋並加載本機的 `libopus-0.x64.dll`，確保解碼器正常初始化。
3. **Opus 解碼容錯保護 (`_safe_decode`)**：
   修補 `Decoder.decode`，若遇到損毀或截斷的音訊封包（拋出 `OpusError`）時，自動填補 20ms 的全 0 靜音 PCM（3840 bytes），防止封包解析執行緒異常終止。
4. **DAVE E2EE 協議解密修補 (`_apply_dave_patch`)**：
   * **背景**：Discord 近期啟用強制 E2EE（DAVE 協議），舊版 `voice_recv` 會將未經 DAVE 解密的密文直接送進 Opus 解碼器，導致解出尖銳靜電噪聲與雜音亂碼。
   * **修補原理**：在 `PacketDecoder._process_packet` 中攔截封包，若 `dave_session.ready` 為真，先呼叫 `vc._connection.dave_session.decrypt(member.id, MediaType.audio, data)` 取得真實 Opus 音訊，再送入解碼器。

---

### 3.2 語音連線建立（Voice Connection）

在執行 `/record` 或 `/join` 時：
1. **驗證使用者狀態**：檢查 `interaction.user.voice.channel`，若未連線則回傳 Ephemeral 提示。
2. **通訊協定轉換**：
   * Discord.py 預設的 `channel.connect()` 僅具備發送音訊功能。
   * 本模組強制使用 `await channel.connect(cls=voice_recv.VoiceRecvClient)`，建立具備語音接收與 Socket 監聽能力的連線。
   * 若 Bot 已由一般客戶端連線至該頻道，會先斷線並重新以 `VoiceRecvClient` 建立連線。
3. **開啟穿透模式**：
   呼叫 `dave_session.set_passthrough_mode(True, 10)`，確保金鑰交換期間之通訊流暢。

---

### 3.3 音訊接收與時間軸還原（Audio Ingestion & Silence Filling）

音訊擷取核心為繼承自 `voice_recv.AudioSink` 的自訂接收器 `StatsSink`：

1. **即時回應防超時**：
   Discord 要求應用程式在 3 秒內回應互動。因此指令收到後會立即送出提示訊息，防止 Slash Command 逾時。
2. **非同步監聽啟動**：
   執行 `vc.listen(sink=s_sink)`，底層 Reader 執行緒開始接收 UDP 語音封包。
3. **時間軸精準還原（Timestamp-based Silence Insertion）**：
   * Discord 語音機制具備 VAD（Voice Activity Detection），使用者未發言時不會傳送任何封包。
   * 若單純拼接收到的音訊，會使所有發言緊黏在一起、失去時間間隔。
   * `StatsSink.write()` 紀錄上一封包的 `timestamp`，當同使用者再次發言時，計算時間差值：
     $$\text{missing\_samples} = \text{timestamp} - \text{last\_timestamp} - 960$$
     若有間隙，即產生對應長度的全 0 靜音 PCM 幀（透過 `DummyData`）寫入底層 `WaveSink`，使錄音檔時間長度與真實世界一致。
4. **流量與時長統計**：
   以 `user.id` 為鍵值，即時累加封包計數與位元組數據：
   * 發言時長：$$\text{packets} \times 0.02 \text{ 秒}$$
   * 接收總量：累計之 PCM bytes。

---

### 3.4 錄音終止、轉碼與發送（Post-processing & Upload）

錄音計時（`await asyncio.sleep(duration)`）結束後：

1. **停止接收與安全等待**：
   * 呼叫 `vc.stop_listening()` 停止讀取 Socket。
   * 透過 `cleanup_event.wait(timeout=10.0)` 等待 `StatsSink.cleanup()` 確保 `wave` 檔案標頭更新、磁碟緩衝區完全刷新並關閉檔案控制代碼。
2. **空錄音過濾**：
   若檔案大小 $\le 44\text{ bytes}$（僅 WAV 標頭無音訊數據），視為完全無語音活動並向使用者提示。
3. **格式轉碼與上傳限制適配**：
   * **MP3 選項**：若使用者指定 `file_types=2`，呼叫 `tools/ffmpeg.exe` 進行轉碼：
     ```bash
     ffmpeg -y -i input.wav -acodec libmp3lame -ab 192k output.mp3
     ```
   * **檔案大小超限保護**：Discord Bot 上傳上限為 25MB。若錄製之 WAV 檔案超過 24MB，系統會自動啟動 FFmpeg 壓縮為 192k MP3 後再行上傳。
4. **訊息與統計表格回傳**：
   產生 Markdown 格式化統計表格：
   ```text
   ## Statistics: 
   ```text
   User: Alice                    | Speak: 4.20s                   | packets: 806400 bytes         
   User: Bob                      | Speak: 1.80s                   | packets: 345600 bytes         
   ```
   ```
   透過 `_send_followup()` 安全寄出音訊附件。
5. **垃圾清理（Garbage Collection）**：
   在 `finally` 區塊中安全刪除位於 `assets/tmp/` 的暫存 `.wav` 與 `.mp3` 檔案，確保伺服器磁碟不殘留檔案。

---

## 4. 指令規格與參數定義

| 指令名稱 | 參數 | 類型 / 選項 | 預設值 | 說明 |
| :--- | :--- | :--- | :--- | :--- |
| `/join` | 無 | - | - | 使機器人加入發起者所在的語音頻道 |
| `/leave` | 無 | - | - | 使機器人退出目前所在的語音頻道 |
| `/record` | `file_types` | `Choice[int]`<br>• `1`: `wav`<br>• `2`: `mp3` | `1` (wav) | 選擇錄音輸出的檔案容器格式 |
| `/record` | `time` | `Range[int, 1, 600]` | `10` | 錄音持續秒數（支援 1 至 600 秒） |

---

## 5. 相關檔案與維護依賴

* 核心實作：[Cogs/cog_voice.py](file:///E:/Project/Discord-py-bot-K/Cogs/cog_voice.py)
* 音訊解碼庫：`libopus/libopus-0.x64.dll`
* 轉碼執行檔：`tools/ffmpeg.exe`
* 暫存存放路徑：`assets/tmp/`
