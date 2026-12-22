# AI 智慧室內環境監控系統｜完整使用手冊

本手冊說明如何從新環境安裝與接線，完成韌體設定、Mosquitto、Python Receiver、Flask Dashboard、Ollama 啟動與測試。測試範例數值只說明欄位/門檻，不是實測資料；正式 Dashboard 與 CSV 使用感測器真實資料。

## 第一章：系統介紹

### 1.1 專題目的與功能

本專題以 AMB82-MINI 與 BME280 讀取溫度、相對濕度、氣壓，透過 Wi-Fi/MQTT 傳到 Windows 電腦，將有效讀值持續追加至 CSV，並以 Flask Dashboard 顯示。門檻式規則監測溫度/濕度；本機 Ollama/Qwen3:8b 在使用者按鈕要求時提供家電使用建議。本系統不控制家電，不生成缺漏讀值，也不使用 Isolation Forest。

功能包括：BME280 校正參數及 Bosch 補償；Wi-Fi/MQTT 重連；CSV 追加；每 2 秒 Dashboard 更新；1 分鐘至 24 小時曲線與統計；可改溫濕度門檻；連續三筆異常/正常確認；事件歷史；按需 LLM 建議。

### 1.2 架構與資料流程

```mermaid
flowchart LR
  BME[BME280] -->|I2C 0x76| MCU[AMB82-MINI]
  MCU -->|Wi-Fi / MQTT| MQ[Mosquitto Broker]
  MQ -->|environment/amb82/sensor| RX[Python MQTT Receiver]
  RX --> CSV[(data/environment_data.csv)]
  CSV --> APP[Flask API / Dashboard]
  APP --> RULE[門檻式異常偵測]
  RULE --> EVENT[(異常事件 CSV)]
  APP -->|使用者按鈕；異常才推論| OLLAMA[Ollama / Qwen3:8b]
  OLLAMA --> APP
  APP --> WEB[瀏覽器]
```

資料路徑為感測器 → 開發板 → Broker → Receiver → CSV → Flask → Browser。Ollama 路徑只在請求建議時啟動。

## 第二章：硬體準備

### 2.1 清單

AMB82-MINI、GY-BME/P280 六接腳環境感測器、400 孔麵包板、六條杜邦線、可傳資料的 USB 線、Windows 電腦與可互通的 Wi-Fi LAN。供電使用開發板 3.3 V；請勿接錯電源或將 5 V 加到 3.3 V 感測器模組。

### 2.2 實際接線

| AMB82-MINI | BME280 | 說明 |
|---|---|---|
| VDD33 | VCC | 3.3 V |
| GND | GND | 共地 |
| Pin 13 | SCL | I2C clock |
| Pin 12 | SDA | I2C data |
| VDD33 | CSB | 選 I2C 模式 |
| GND | SDO | 位址選擇 0x76 |

目前韌體的接線設定為 SDA Pin 12、SCL Pin 13、I2C address 0x76，透過 register 0xD0 確認 Chip ID 0x60。韌體使用 `Wire.begin()`。I2CScanner 在 `I2CScanner/I2CScanner.ino`。

### 2.3 接線檢查

先斷開 USB 再插拔線，檢查 Pin 12/13 沒有對調、VDD33/GND 沒短路、CSB 接高、SDO 接地。若無法初始化，先重新檢查供電及 I2C，再上傳 Scanner 看能否讀到 0x76 的 0x60。不要只憑 scanner 顯示地址列表推斷 ACK 正常。

## 第三章：Arduino 開發環境

### 3.1 Arduino IDE 與 AmebaPro2 SDK

1. 從 [Arduino IDE 官網](https://www.arduino.cc/en/software) 安裝 Windows 版。
2. Arduino IDE「檔案 → 偏好設定」的 Additional Boards Manager URLs 加入 Realtek RTL8735B 官方套件網址：  
   `https://github.com/Ameba-AIoT/ameba-arduino-pro2/raw/main/Arduino_package/package_realtek_amebapro2_index.json`
3. 「工具 → 開發板 → 開發板管理員」搜尋 Realtek/Ameba，安裝 Realtek AmebaPro2 boards。
4. 選 AMB82-MINI。專案使用 SDK `4.0.9-build20250805`，Arduino CLI FQBN 為 `realtek:AmebaPro2:Ameba_AMB82-MINI`。
5. USB 連線後，在「工具 → 連接埠」選正確 COM port。裝置管理員「連接埠 (COM 和 LPT)」可確認。USB 線需支援資料。

官方安裝選單可能依 IDE/SDK 版本略有變化，參考 [Realtek AmebaPro2 官方 SDK 說明](https://aiot.realmcu.com/en/latest/arduino/sdk_tw/sdk_download/index.html)。

### 3.2 必要函式庫與感測器 sketch

韌體需要 AmebaPro2 SDK 的 `Wire.h`、`WiFi.h`、`PubSubClient.h`。BME280 使用 Wire 讀取暫存器、晶片內校正係數與 Bosch 補償，不需 Adafruit BME280 Library。只感測不連網版為 `firmware/BME280_Test/BME280_Test.ino`；網路版為 `firmware/EnvironmentalMonitor/EnvironmentalMonitor.ino`。

### 3.3 Wi-Fi 與 Broker 設定

公開範例是 `firmware/EnvironmentalMonitor/config.example.h`。複製成被 Git 忽略的本機設定：

```powershell
Copy-Item firmware\EnvironmentalMonitor\config.example.h firmware\EnvironmentalMonitor\config.h
notepad firmware\EnvironmentalMonitor\config.h
```

填入 `WIFI_SSID`、`WIFI_PASSWORD)。以 `ipconfig` 查執行 Mosquitto 之電腦的 LAN IPv4，將 IP 的四個數字填入 `MQTT_BROKER_IP_1` 到 `_4`。`MQTT_PORT` 預設 1883、Topic 為 `environment/amb82/sensor)、Device ID 為 `amb82-01`。

初次用 `WIFI_ONLY_MODE 1` 測 Wi-Fi；Serial 有 IP 後再設為 `0` 並重新編譯燒錄以發 MQTT。SSID/密碼不要提交至 GitHub。

### 3.4 編譯、燒錄與 Serial Monitor

Arduino IDE 開啟 `firmware/EnvironmentalMonitor/EnvironmentalMonitor.ino`，選 board/COM port，按 Verify，再按 Upload。Serial Monitor baud rate 設 **115200**。

已安裝 Arduino CLI 時可用：

```powershell
arduino-cli compile --clean --fqbn realtek:AmebaPro2:Ameba_AMB82-MINI firmware/EnvironmentalMonitor
arduino-cli upload -p COM3 --fqbn realtek:AmebaPro2:Ameba_AMB82-MINI firmware/EnvironmentalMonitor
arduino-cli monitor -p COM3 -c baudrate=115200
```

將 COM3 換成裝置管理員實際 COM port。燒錄會改變開發板程式，請確認目標與設定。只掃 I2C 可燒 `I2CScanner/I2CScanner.ino`。

### 3.5 正常訊息

開機應有 BME280 初始化成功（Chip ID 0x60）、Network mode。Wi-Fi 成功時輸出 `Wi-Fi connected; IP=...`；非 Wi-Fi-only 模式 Broker 成功時輸出 `MQTT connected.`。接著約每 2 秒一行 uptime、Temp、RH、Pressure、Publish。錯誤會以 ERROR 顯示；感測讀取失敗不會發布假值。

## 第四章：Python 環境建置

1. 安裝 Python 3.11 或更新的 Python 3.x。
2. GitHub clone 後切換專案根目錄；也可下載 ZIP 解壓。
3. 建立虛擬環境並安裝依賴：

```powershell
cd <專案資料夾>
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

若沒有 Python 3.11，可用已安裝版本的 `python -m venv .venv`。requirements 約束 Flask 3.x 與 paho-mqtt 2.x；Ollama HTTP 使用 Python 標準函式庫。建議由專案根目錄執行指令。

## 第五章：MQTT 環境建置

### 5.1 安裝與設定 Mosquitto

從 [Mosquitto 官方下載頁](https://mosquitto.org/download/) 安裝 Windows Broker 及 CLI tools。專案 `mqtt/mosquitto.conf`：

```conf
listener 1883 0.0.0.0
allow_anonymous true
log_dest stdout
```

此開發設定監聽可達的 IPv4 介面並允許匿名連線。沒有認證/加密，只能用於可信任私人 LAN；不要做 Router port forwarding，也不要暴露 TCP 1883 至公網。正式部署請設帳密、ACL 與加密。

### 5.2 IP 與同網路要求

```powershell
ipconfig
```

找連線中網卡的 IPv4 address。AMB82-MINI 的 Broker IP 要填 Windows PC LAN IP，**不可填 127.0.0.1**。PC 與板子須能在 LAN 互通；Guest Wi-Fi/client isolation 可能阻擋互連。

Receiver 的 `--host` 是 Receiver 要連的 Broker。Broker 與 Receiver 同一台電腦時可用 `127.0.0.1`；Broker 在其他電腦則用 Broker 的 LAN IP。程式預設 host 是開發者環境 `YOUR_MQTT_BROKER_IP`，新使用者應明確提供自己的位置。

### 5.3 啟動與 Windows Firewall

在專案根目錄的 PowerShell：

```powershell
& "$env:ProgramFiles\mosquitto\mosquitto.exe" -c "$PWD\mqtt\mosquitto.conf" -v
```

若路徑不同，換成實際 mosquitto.exe。需要 LAN 入站時，以管理員 PowerShell 在 Private profile 開 TCP 1883：

```powershell
New-NetFirewallRule -DisplayName 'AMB82 MQTT 1883 Private LAN' -Direction Inbound -Protocol TCP -LocalPort 1883 -Action Allow -Profile Private
```

測試後可移除：`Remove-NetFirewallRule -DisplayName 'AMB82 MQTT 1883 Private LAN'`。不應套用 Public profile。

### 5.4 Topic、JSON 與 pub/sub 測試

正式 Topic 是 `environment/amb82/sensor`。韌體 JSON 欄位為：

```json
{
  "device_id": "amb82-01",
  "temperature_c": 26.60,
  "humidity_pct": 58.87,
  "pressure_hpa": 1014.65,
  "uptime_ms": 2000
}
```

這只是格式範例，不代表實測值。Receiver 在電腦端為資料加 timestamp。

正式 topic 訂閱：

```powershell
mosquitto_sub -h 127.0.0.1 -p 1883 -t environment/amb82/sensor -v
```

只有 Broker 在同一台 PC 才用 loopback。先測純 Broker pub/sub 可用獨立測試 topic，避免 fixture 進正式 CSV：

```powershell
# 視窗 A
mosquitto_sub -h 127.0.0.1 -p 1883 -t environment/amb82/test -v
# 視窗 B
mosquitto_pub -h 127.0.0.1 -p 1883 -t environment/amb82/test -m "broker-test"
```

不要把測試 JSON 發到正式 topic 並同時執行正式 Receiver，否則 Receiver 會將其追加到 CSV。

## 第六章：Ollama 與 LLM

從 [Ollama Windows 官方頁](https://ollama.com/download/windows) 安裝後執行：

```powershell
ollama --version
ollama pull qwen3:8b
ollama run qwen3:8b
```

互動測試可輸入繁體中文，Ctrl+C 離開。查程序/模型：

```powershell
ollama ps
ollama list
```

Ollama Windows 通常會背景提供服務；未啟動時另開視窗執行 `ollama serve`。本專案 API 為 `http://127.0.0.1:11434/api/chat`，temperature 0.1、stream false、think false。可用 PowerShell 測 API：

```powershell
$body = @{
  model = 'qwen3:8b'
  messages = @(@{ role = 'user'; content = '請以繁體中文簡短回覆模型連線正常。' })
  stream = $false
  think = $false
  options = @{ temperature = 0.1 }
} | ConvertTo-Json -Depth 5
Invoke-RestMethod -Uri 'http://127.0.0.1:11434/api/chat' -Method Post -ContentType 'application/json; charset=utf-8' -Body ([System.Text.Encoding]::UTF8.GetBytes($body))
```

Ollama 模型頁目前列出 Qwen3:8b Q4_K_M 約 5.2 GB；另留系統載入空間。[模型詳情](https://ollama.com/library/qwen3%3A8b)。Ollama 可依相容 GPU/driver 使用 GPU，否則可用 CPU，但速度通常較慢。所需 RAM/VRAM 與速度受模型量化、上下文長度、其他工作負載影響，不能用固定秒數保證。

Ollama 未啟動會顯示服務錯誤；模型不存在先 `ollama pull qwen3:8b`。正常環境由 Python 直接回覆，無需 Ollama。

## 第七章：完整系統啟動

確認 AMB82-MINI 與 Mosquitto PC 位於可互通 LAN、`config.h` IP 正確、韌體已燒錄 `WIFI_ONLY_MODE 0`。四個 Terminal 各有用途：

### Terminal 1：Mosquitto Broker

```powershell
cd <專案根目錄>
& "$env:ProgramFiles\mosquitto\mosquitto.exe" -c "$PWD\mqtt\mosquitto.conf" -v
```

正常時會看到 1883 listener 與 client connect log。

### Terminal 2：Python MQTT Receiver

```powershell
cd <專案根目錄>
.\.venv\Scripts\Activate.ps1
# Broker 同機：
python backend\mqtt_receiver.py --host 127.0.0.1 --port 1883
# Broker 不在此機時改為 Broker IPv4：
# python backend\mqtt_receiver.py --host <BROKER_IPV4> --port 1883
```

參數為 `--host`、`--port`、`--topic`。正常先印 Connected/subscribed，收到有效訊息印接收時間與 CSV appended。按 Ctrl+C 停止。

### Terminal 3：Ollama

若桌面背景服務未啟動：

```powershell
ollama serve
```

另開視窗可用 `ollama list` 確認模型。服務需在 Flask 所在同台 PC，因程式連 127.0.0.1:11434。

### Terminal 4：Flask

```powershell
cd <專案根目錄>
.\.venv\Scripts\Activate.ps1
python backend\app.py
```

正常時 Flask listening on 127.0.0.1:5000。開啟 [http://127.0.0.1:5000](http://127.0.0.1:5000)。本機頁面與 API可用即表示 Flask 起動；有新感測 row 才代表資料鏈路也正常。

### 開發板 Serial Monitor

設 115200 baud。確認 BME280 初始化成功、Chip ID 0x60、Wi-Fi connected 及 IP、MQTT connected。之後每約 2 秒一列，publish status 應為 published。Wi-Fi-only mode 則顯示 wifi-only。程式對 I²C/感測錯誤不發佈替代數值。

## 第八章：Dashboard 操作

- 三張卡顯示最新溫度 °C、相對濕度 %RH、氣壓 hPa 及資料年齡。
- 時間範圍可選 1m、5m、15m、1h、24h；曲線下方顯示 min/max/avg。
- 顯示 device ID、有效 CSV 筆數、最後接收時間與在線狀態。
- 「下載 CSV」下載正式感測資料；檔案不存在會回傳 404。
- 點「設定門檻」修改溫度/濕度上下限，輸入範圍及上下限順序會驗證；存入 `config/anomaly_thresholds.json`，重新啟動保留。
- 最新單筆越界時對應數值卡立即紅色警示；連續規則主狀態另計。
- 異常事件顯示原因、開始及恢復時間、數值資訊。
- 「產生 AI 建議」按下才請求。顯示目前狀態、設備、設定值、時間、後續方式、AI 分析時間、sensor timestamp 和模型/方法。舊建議保留原時間，不代表目前讀值。

## 第九章：異常偵測演算法

以 T 表示溫度、RH 表示濕度：

```text
T < temperature_low_c        => 溫度過低
T > temperature_high_c       => 溫度過高
RH < humidity_low_pct        => 濕度過低
RH > humidity_high_pct       => 濕度過高
其餘                         => 本筆在範圍內
```

預設為 18–30 °C、40–70 %RH；嚴格小於/大於，等於門檻不算越界。氣壓只監測。

程式驗證 timestamp/值、按時間排序及去重，只處理游標之後的新 timestamp。連續兩筆間隔大於 10 秒會清除 pending anomaly/recovery count。三筆連續越界開一個事件；持續越界只更新此事件。三筆連續正常才填 recovered_at。最新資料不存在或超過 10 秒為 offline，舊值不得判定為即時正常。初始化不重播所有歷史事件。

事件 CSV 記錄 event/device ID、開始/確認/恢復時間、異常類型，以及 start/last/recovery 溫濕壓。執行游標存於 `data/anomaly_state.json`。

```mermaid
flowchart TD
  A[讀 CSV 快照] --> B[驗證、排序、timestamp 去重]
  B --> C{是否新資料}
  C -->|否| Z[不重複處理]
  C -->|是| D{間隔 > 10 秒}
  D -->|是| E[清除未完成連續計數]
  D -->|否| F[比較溫濕度門檻]
  E --> F
  F --> G{已開啟事件}
  G -->|否且越界| H[異常 count + 1]
  H --> I{count >= 3}
  I -->|是| J[建立事件]
  I -->|否| P[等待新資料]
  G -->|是且越界| K[更新同一事件]
  G -->|是且正常| L[正常 count + 1]
  L --> M{count >= 3}
  M -->|是| N[記恢復時間]
  M -->|否| P
  G -->|否且正常| O[異常 count 歸零]
```

## 第十章：LLM 智慧家電建議

使用 Qwen3:8b 與本機 Ollama HTTP Chat API。只有按按鈕才呼叫 `POST /api/llm/analyze`，頁面兩秒輪詢不執行推論。Python 提供 device ID、溫度、濕度、目前溫濕門檻、門檻違規/確認狀態、在線狀態、感測時間；不傳氣壓。資料過期/離線拒絕產生即時建議。正常狀態由 Python 直接回覆「不需額外開啟設備」。

#### System Prompt 內容摘要

模型系統提示的實際規則如下：

> 你是一個智慧室內環境家電使用建議助理。根據系統提供的實際溫度、濕度及異常判斷結果，提供簡潔的家電使用建議。溫度過高建議使用冷氣，溫度過低建議使用暖氣；相對濕度過高建議使用除濕機，過低建議使用加濕器。高溫高濕優先考慮冷氣或冷氣除濕；高溫低濕先降溫再確認是否需要加濕。多項異常考慮設備順序；正常時不建議額外開設備。不推測原因、不分析氣壓、不捏造設備/感測資訊。設定值符合使用者門檻及設備合理使用條件。建議運轉時間是初步估計，運轉後必須重新確認讀值，不保證指定時間內恢復正常。使用繁體中文，只輸出五個必要欄位的 JSON，不輸出 Markdown。


System Prompt 要求繁體中文 JSON 五欄：環境狀態、建議設備、設定值、運轉時間、後續處理。高溫→冷氣、低溫→暖氣、高濕→除濕機、低濕→加濕器；複合異常考慮順序。不得猜原因/氣壓/感測資訊；設定應依使用者門檻；時間為初步估計，需之後重測且不保證恢復。Python 驗證回應 JSON 與五個非空欄位；服務未啟動、模型不存在、回應格式錯誤會回報錯誤。舊建議連同兩種時間保留。

LLM 只提出建議，並不控制冷氣、暖氣、除濕機或加濕器。使用者須自行判斷設定，運轉一段時間後重新查看實測值。

## 第十一章：功能測試及成果分類

### 11.1 單元測試

於根目錄執行：

```powershell
python -m unittest discover -s tests -v
```

目前測試涵蓋正常（26.93 °C/58.55 %RH）、高溫（30.31/55.07）、低溫、低濕、高濕、複合（30.35/90.10）、三筆恢復、離線、資料間隔、門檻設定重載及 LLM offline/model missing/Ollama unavailable。這些測試值僅存在記憶體/暫存檔，不寫正式 CSV。Mock Ollama 測試驗證 HTTP payload/錯誤路徑，不代表每個情境都做實際模型推論。

### 11.2 用真實資料快速測門檻

1. 確認 CSV/卡片持續更新並記下目前實際讀值。
2. 暫時把某一上限設為低於目前實際值（或下限高於讀值），仍保持上下限合法。
3. 等三筆新資料：數值卡應即時標警告，主狀態第三筆後為異常，異常事件只新增一筆。
4. 將門檻改回適當範圍，等待三筆正常資料，事件應有恢復時間。
5. 此測法改門檻，不偽造感測讀值；操作正式事件檔前可先備份。

### 11.3 各情境的通過與失敗判斷

| 情境 | 通過標準 | 失敗訊號 |
|---|---|---|
| 正常環境 | 在線且值在界內，主狀態正常；卡片顯示實值 | 無新資料仍顯示即時正常，或用零值代替 |
| 高溫 / 低溫 | 單筆卡片立即標警告；連續三筆後出現對應事件 | 三筆未確認即開正式事件，或異常類型不符 |
| 高濕 / 低濕 | 判斷 RH 上/下限並記對應類型 | 氣壓造成門檻警告，或濕度方向顛倒 |
| 複合異常 | 一筆事件可包含同時越界的類型 | 相同持續異常因 API 輪詢重複建事件 |
| 異常恢復 | 三筆新正常資料後填恢復時間 | 單筆正常即關閉，或已恢復事件不更新 |
| 設備離線 | 最新資料超過 10 秒標離線；新的 LLM 即時分析被拒絕 | 舊資料仍標即時正常或產生新建議 |
| Ollama 未啟動 | 異常分析顯示服務錯誤且即時 Dashboard 繼續更新 | Flask 監控被推論卡住或出現假建議 |


### 11.3 成果與尚待驗證

專題使用者先前回報 BME280/I²C、Wi-Fi、MQTT、Mosquitto、Receiver、CSV 與 Dashboard 實際正常。本工作期間已執行 Python/JavaScript 語法檢查、單元/API 測試，並確認 Ollama API/模型及一次隔離實際推論。單元測試不替代新電腦的板子、網路、防火牆、GPU 效能實測；新下載者需按本手冊重測。

## 第十二章：常見問題排除

### Arduino 燒錄失敗

關閉 Serial Monitor 等占用 COM port 程式；確認 USB 資料線、裝置管理員 COM port、board/FQBN、SDK 及正確 sketch 資料夾。重新接 USB 後 COM 編號可能改變。依板版指南進入 boot/upload mode。

### BME280/I2C 讀不到

檢查 3.3 V/GND、SDA Pin 12、SCL Pin 13、CSB 高、SDO 地。確認 0x76、Chip ID 0x60。執行 I2CScanner；若仍卡住先看每個 DEBUG 最後停在哪個 Wire 呼叫，不要猜地址或改 SDK。

### Wi-Fi 失敗

核對 SSID/密碼大小寫、訊號與網路允許設備接入。用 `WIFI_ONLY_MODE 1` 先測，serial 應顯示連線狀態及 IP。Guest network/client isolation 可能禁止開發板連 PC。

### MQTT 失敗

確認 Broker 仍運作、listener 1883、韌體 `WIFI_ONLY_MODE 0`、Broker IP 是 Windows LAN IP，不是 127.0.0.1；確認 Private firewall 及 topic 完全相同。看 serial MQTT state。

### MQTT 已連線但 Receiver 無資料

Receiver host 指向 Broker：同 PC 用 127.0.0.1，其他 PC 用 Broker IPv4；檢查 `--port`、`--topic`。確認韌體 publish 欄位為 published，Receiver 有 subscribed log。不可把 Broker IP 與 Receiver host 混為一談。

### PC IP 改變

`ipconfig` 查新 IPv4，更新開發板本機 config.h 四個 octet，再重新編譯燒錄。Receiver 若與 Broker 同機仍可使用 127.0.0.1。

### Port 1883 被占用

```powershell
Get-NetTCPConnection -LocalPort 1883 -State Listen
```

確認既有 Mosquitto 服務，避免再開第二個。換 port 必須同步改 Mosquitto、韌體 `MQTT_PORT`、Receiver `--port`。

### Port 5000 被占用

```powershell
Get-NetTCPConnection -LocalPort 5000 -State Listen
```

停止占用程序，或一致調整 `backend/app.py` 的 port 及使用網址。

### Dashboard 無資料

確認 Receiver 有最新 appended，Flask 讀同一專案根目錄的 data CSV，板子 publish successful。最新資料超過 10 秒會 offline。全新 clone 沒 CSV 時顯示等待狀態，不會填假值。

### Ollama API 無法連線/模型未下載/推論太慢

執行 `ollama ps`、`ollama list`，服務未啟動則 `ollama serve`，模型未下載則 `ollama pull qwen3:8b`。本機預設 API port 11434；若改過 URL，需同步改 `backend/llm_advisor.py`。CPU 可推論但可能較慢；檢查 RAM/VRAM/GPU driver，不要連續重複提交。感測輪詢不依賴 Ollama。

### CSV 中文亂碼

CSV 為 UTF-8。Excel 用「資料 → 從文字/CSV」匯入並指定 UTF-8，不要以錯誤編碼覆蓋原檔。感測 CSV 欄位主要為英數；異常事件文字以 UTF-8 儲存。

---

以上流程依目前程式和設定撰寫。不同板版、權限、Arduino/Realtek SDK、Windows 網路策略可能使操作畫面不同；請先用錯誤輸出定位，不要直接更改核心 I2C/MQTT 流程。

