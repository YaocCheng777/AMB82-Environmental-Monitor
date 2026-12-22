# AI 智慧室內環境監控系統

以 AMB82-MINI、BME280、MQTT、Python、Flask 與本機 Ollama 建立的室內環境監測專題。系統讀取真實溫度、相對濕度與氣壓，經區域網路送到電腦並寫入 CSV，再以 Dashboard 顯示歷史趨勢與門檻警告。使用者可按鈕請求 Qwen3:8b 提供家電使用建議；系統不會控制家電。

## 專題目的

練習嵌入式 I²C 感測、Wi-Fi/MQTT 傳輸、資料持續儲存、網頁視覺化、規則式異常偵測，以及本機大型語言模型整合。每一層可單獨測試，網路或 LLM 暫時不可用時，不會偽造感測讀值。

## 主要功能

- AMB82-MINI 以 BME280 讀取溫度、相對濕度、氣壓；使用晶片校正參數及 Bosch 補償公式。
- Wi-Fi 斷線後重試；MQTT 連線失敗時持續重試，感測採樣排程獨立。
- MQTT topic：`environment/amb82/sensor`；Python Receiver 驗證訊息並附上電腦接收時間，追加到 CSV。
- Flask Dashboard 每兩秒更新最新值、時間序列、統計、設備狀態及 CSV 下載。
- 溫度與濕度可修改上下限；單筆卡片警告即時呈現，三筆連續異常才開事件，三筆連續正常才結束事件。
- 本機 Ollama `qwen3:8b` 按需提出家電建議，不加入監控輪詢。
- 單元測試涵蓋門檻狀態、離線、設定載入、LLM 輸入與錯誤處理。

## 系統架構

```mermaid
flowchart LR
  BME[BME280<br/>I2C 0x76] --> MCU[AMB82-MINI<br/>讀值與 Bosch 補償]
  MCU -->|Wi-Fi / MQTT| MQ[Mosquitto<br/>環境/amb82/sensor]
  MQ --> RX[Python MQTT Receiver]
  RX --> CSV[(data/environment_data.csv)]
  CSV --> WEB[Flask Dashboard]
  WEB -->|溫濕度門檻規則| EVENT[(異常事件 CSV)]
  WEB -->|按鈕請求，僅異常時推論| OLLAMA[本機 Ollama<br/>Qwen3:8b]
  OLLAMA --> WEB
  WEB --> USER[瀏覽器]
```

## 硬體設備與接線

| AMB82-MINI | BME280/GY-BME/P280 | 說明 |
|---|---|---|
| VDD33 | VCC | 3.3 V |
| GND | GND | 共地 |
| Pin 13 | SCL | I²C 時鐘 |
| Pin 12 | SDA | I²C 資料 |
| VDD33 | CSB | 選擇 I²C 模式 |
| GND | SDO | I²C 位址選擇為 0x76 |

韌體使用位址 `0x76`，透過暫存器 `0xD0` 檢查 BME280 Chip ID `0x60`。請勿將 5 V 接到感測器的 3.3 V 供電腳。

## 軟體環境

| 元件 | 本專案使用 |
|---|---|
| OS | Windows 10/11、PowerShell |
| Arduino | Arduino CLI 1.5.1（本工作目錄檢查環境）；Arduino IDE 可搭配使用 |
| Board package | Realtek AmebaPro2 SDK 4.0.9-build20250805 |
| FQBN | `realtek:AmebaPro2:Ameba_AMB82-MINI` |
| Python | 建議 Python 3.11 或更新的 3.x |
| 套件 | Flask 3.x、paho-mqtt 2.x（版本範圍見 `requirements.txt`） |
| 本機程式檢查版本 | Python 3.13.5、Flask 3.1.0、paho-mqtt 2.2.0 |
| MQTT | Mosquitto 2.x 相容設定 |
| LLM | Ollama 本機 API、`qwen3:8b` |

韌體使用 Realtek SDK 提供的 `Wire`、`WiFi` 及 `PubSubClient`；BME280 讀取與補償程式直接使用 Wire，不需安裝 Adafruit BME280 Library。Python 使用標準函式庫呼叫 Ollama，沒有另外安裝 AI SDK。

## 專案目錄

```text
.
├── backend/
│   ├── app.py                         Flask 路由、CSV API、異常及 LLM API
│   ├── anomaly.py                     時序去重、門檻判斷、事件持久化
│   ├── llm_advisor.py                 Ollama 狀態與按需家電建議
│   ├── mqtt_receiver.py               MQTT 接收、驗證、CSV 追加
│   ├── templates/index.html           Dashboard 結構
│   └── static/{css,js}/               樣式及瀏覽器邏輯
├── config/anomaly_thresholds.json     可公開的門檻預設值
├── data/.gitkeep                      保留空資料夾；執行資料不納入 Git
├── docs/USER_MANUAL.md                完整使用手冊
├── firmware/
│   ├── BME280_Test/                   感測器測試韌體
│   ├── BME280_Backup/                 感測器備份 sketch（保留參考）
│   └── EnvironmentalMonitor/          Wi-Fi/MQTT 完整韌體與設定範本
├── I2CScanner/I2CScanner.ino          I²C 掃描及晶片辨識工具
├── mqtt/mosquitto.conf                區域網路開發 Broker 設定
├── tests/                             Python 單元測試
├── .gitignore                         忽略私人設定、執行資料及產物
└── requirements.txt                   Python 相依套件
```

## 快速安裝與啟動

### 1. 取得程式並建立 Python 環境

```powershell
git clone <YOUR_GITHUB_REPOSITORY_URL>
cd AMB82-Environmental-Monitor
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

若 PowerShell 阻擋虛擬環境啟用，可在目前視窗執行 `Set-ExecutionPolicy -Scope Process RemoteSigned` 後再啟用。

### 2. 建立本機韌體設定

```powershell
Copy-Item firmware\EnvironmentalMonitor\config.example.h firmware\EnvironmentalMonitor\config.h
notepad firmware\EnvironmentalMonitor\config.h
```

填入 `YOUR_WIFI_SSID`、`YOUR_WIFI_PASSWORD`，並將 `YOUR_MQTT_BROKER_IP` 的四個 IPv4 octet 改為執行 Mosquitto 的電腦 IP。設定檔 `config.h` 會被 Git 忽略，勿解除忽略或提交。

### 3. 啟動 Broker、Receiver、Ollama、Dashboard

先安裝 Mosquitto 與 Ollama，完成模型下載（詳見使用手冊）。在各自 PowerShell 視窗執行：

```powershell
# Terminal 1：Mosquitto Broker（在專案根目錄）
& "$env:ProgramFiles\mosquitto\mosquitto.exe" -c "$PWD\mqtt\mosquitto.conf" -v

# Terminal 2：Receiver；Broker 同機才使用 127.0.0.1
python backend\mqtt_receiver.py --host 127.0.0.1 --port 1883

# Terminal 3：Flask Dashboard
python backend\app.py
```

Ollama Windows 安裝後通常會以背景服務提供 API。若未啟動，可另開視窗執行 `ollama serve`。開啟 [http://127.0.0.1:5000](http://127.0.0.1:5000)。

### 4. 編譯與燒錄韌體

先依使用手冊安裝 Realtek AmebaPro2 board package，並設定 `config.h`。首次建議設 `WIFI_ONLY_MODE 1`，確認 Wi-Fi 後改為 `0` 以啟用 MQTT。

```powershell
arduino-cli compile --clean --fqbn realtek:AmebaPro2:Ameba_AMB82-MINI firmware/EnvironmentalMonitor
arduino-cli upload -p COM3 --fqbn realtek:AmebaPro2:Ameba_AMB82-MINI firmware/EnvironmentalMonitor
arduino-cli monitor -p COM3 -c baudrate=115200
```

燒錄會改變開發板韌體，請先確定 COM port；本專案不會在安裝或啟動 Dashboard 時自動燒錄。

## Dashboard 功能

- 顯示最新溫度、相對濕度、氣壓及最後資料年齡。
- 1 分鐘、5 分鐘、15 分鐘、1 小時與 24 小時時間範圍曲線及 min/max/avg 統計。
- 設備在線狀態、最後更新時間、CSV 有效列數及 CSV 下載。
- 使用者可修改溫度/濕度上下限，數值驗證並存至 `config/anomaly_thresholds.json`。
- 超過 10 秒無新資料會顯示離線；舊讀值會標為最後收到資料，不視為目前正常。
- 「產生 AI 建議」按鈕只在點擊時呼叫分析 API；保留建議分析時間與其依據的感測時間。

## 門檻式異常偵測

只判斷溫度與相對濕度；氣壓只顯示與記錄。條件是嚴格小於/大於，等於門檻仍屬範圍內：

```text
T < T_low  -> 溫度過低       T > T_high -> 溫度過高
RH < RH_low -> 濕度過低     RH > RH_high -> 濕度過高
```

預設值為溫度 18–30 °C、濕度 40–70 %RH。最新單筆越界會標紅對應數值卡。每筆唯一時間戳的新有效資料只處理一次；連續三筆越界開啟一個事件，連續三筆回到門檻內結束事件。待確認期間資料間隔大於 10 秒會清除連續計數。設備離線會覆寫畫面狀態為離線，不把舊值當作正常。

事件檔 `data/threshold_anomaly_events.csv` 保存設備、開始/確認/恢復時間、異常類型及開始/最新/恢復讀值。執行游標與目前事件狀態存在 `data/anomaly_state.json`。

## LLM 智慧家電建議

Flask 從最新有效感測資料、使用者目前門檻、瞬時與已確認異常狀態、在線狀態及感測時間組成輸入。氣壓不提供給建議模型。設備離線或資料超過 10 秒時，API 拒絕產生即時建議。環境正常時 Python 直接說明不需額外開設備，不呼叫 LLM；異常時才送到本機 Ollama `/api/chat`，使用 `qwen3:8b`、temperature 0.1、`stream=false`、`think=false`。

System Prompt 要求繁體中文、固定五個欄位（狀態、設備、設定值、時間、後續處理），依溫濕度異常建議冷氣、暖氣、除濕機或加濕器；複合異常要考慮順序、不推測原因、不承諾恢復時間。回應必須是含五個非空字串欄位的 JSON，否則顯示錯誤。建議只供參考，不會控制家電；運轉時間僅為估計，之後須重新讀取感測值。上次成功建議存在被忽略的 `data/llm_last_recommendation.json`。

## 測試與已確認成果

執行單元測試：

```powershell
python -m unittest discover -s tests -v
```

目前測試包含正常、溫度/濕度高低異常、複合異常、三筆恢復、離線、時間間隔、門檻驗證與重載、API 重複請求，以及 LLM normal/offline/model unavailable 等情境。測試感測樣本存於記憶體或暫存目錄，不寫入正式 `data/environment_data.csv`。

本次公開整理後再次執行測試：**16 項通過**；Python compile/syntax check、JavaScript syntax check，以及無 CSV 的新專案等待狀態檢查通過。

已確認成果分層如下：

- 專題使用者先前回報 BME280 I²C/讀值、Wi-Fi、MQTT、Mosquitto、Receiver 與 CSV 實際硬體流程正常。
- 本工作目錄曾實際檢查 Ollama API ready、模型已安裝，並用隔離暫存快照完成一次模型推論。
- 目前 Python 單元測試、Python 語法檢查、JavaScript 語法檢查通過。這些不代表重新下載後的硬體或每台電腦的網路已驗證。

## 系統限制與安全

- MQTT Broker 範例允許匿名連線並監聽區域網路介面，只適合受信任的私人 LAN。不要做 Router port forwarding，不要將 TCP 1883 暴露於公網；正式環境應設定認證、ACL 與加密。
- `data/` 中的感測歷史與異常事件可能帶有居家資訊，預設全部排除於 Git。
- Wi-Fi 密碼與本機設定只放在被忽略的 `firmware/EnvironmentalMonitor/config.h`。公開範例只能使用 placeholder。
- Ollama 使用本機模型，需另行下載約 5.2 GB 的 Q4_K_M 模型檔；推論速度取決於 RAM、GPU/VRAM 與散熱，不設定時間保證。CPU 可執行但可能較慢。[Qwen3:8b 模型頁](https://ollama.com/library/qwen3%3A8b)
- 儀表板與 Broker 預設為本機/區域網路開發設定，不包含登入驗證、TLS、雲端部署、遠端家電控制、LLM 對話或 AI 異常分類。
- 新 clone 若尚無 CSV，Dashboard 顯示等待資料；測試所用 broker/資料不會自動生成正式讀值。

## 完整手冊與展示影片

- [完整使用手冊](docs/USER_MANUAL.md)
- 展示影片：待補（課程成果影片 URL：`<YOUR_DEMO_VIDEO_URL>`）

## 參考文件

- [Arduino IDE 安裝](https://www.arduino.cc/en/software)
- [Realtek AmebaPro2 官方 SDK 安裝說明](https://aiot.realmcu.com/en/latest/arduino/sdk_tw/sdk_download/index.html)
- [Mosquitto 官方下載](https://mosquitto.org/download/)
- [Ollama Windows 安裝](https://ollama.com/download/windows)
- [Ollama Chat API](https://docs.ollama.com/api/chat)
