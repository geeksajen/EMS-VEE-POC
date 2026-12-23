# EMS VEE POC — ETL / Validation · Estimation · Editing

能源管理系統（EMS）15 分鐘電錶資料的 VEE 引擎與人工覆核後台，本機一鍵啟動。

電錶資料進來後，引擎自動偵測異常（缺值、換表歸零、斷線尖峰、凍結值、超過額定），能自動補的用線性內插、同類日平均或電錶總量分攤補值，補不了或有疑慮的交給人在後台覆核。**原始資料與稽核紀錄永遠不可修改**，每一次變更都留下「誰、何時、從什麼值改成什麼值、為什麼」。

**官方網站**：https://geeksajen.github.io/EMS-VEE-POC/ （繁中 / 简中 / English）

**線上示範**：https://geeksajen.github.io/EMS-VEE-POC/demo/ （模擬資料，不必登入；不能上傳檔案，修改也不會保存）

## 畫面截圖

### 覆核總覽
![覆核總覽：KPI、異常佇列與多圖層時序圖](docs/screenshots/01-overview.png)

- **頂部 KPI**：資料完整率、推估佔比、人工編輯佔比、待處理異常數；可切換「全部電錶／目前電錶」。
- **左側異常佇列**：連續的異常區間合併為一個事件，可依狀態、電錶、指標、異常類型篩選。點擊後圖表自動聚焦到事件前後 24 小時，並選取該區間。
- **右側時序圖**：灰色虛線為原始資料，實線為生效值並依狀態著色（藍＝正常、橘＝推估、紫＝人工編輯），紅色三角形與淡紅底色標示未解決異常，紅色虛線為額定上限。滾輪縮放、底部拖拉時間軸、「框選」模式拖曳選取區間，或點擊／Shift＋點擊選取資料點。
- 圖中示範的是照明分錶 kW **連續 6 小時凍結於 67.492**：紅色三角形排成一條水平線。

### 人工編輯確認框
![編輯確認框：原因代碼與備註為必填](docs/screenshots/02-edit-dialog.png)

底部操作列提供「核准原始值」「套用線性內插」「套用同類日平均」「依電錶總量分攤（kWh 斷線）」「手動修改數值（指定值或乘上係數）」。送出前必須選擇 **原因代碼** 並填寫 **備註**；表格逐點預覽目前值與新值。

### 稽核歷史
![稽核時間軸：系統推估、人工核准、人工編輯](docs/screenshots/03-audit-trail.png)

以時間軸列出該電錶所有變更，同一次操作合併成一張卡片（可展開逐點明細、一鍵跳回圖上）。圖中依序可見：

1. **人工核准**：HVAC 超過額定判定為真實的啟動湧流，改回原始值。
2. **系統自動推估**：換表當下的負值差分以線性內插補值。
3. **人工編輯**：再依新舊表讀數人工覆寫該區間，版本由 v2 → v3。

圖表底部的紅色圖釘為「超出刻度」標記：換表造成的原始差分約 −483,700 kWh，圖表不會因此被壓扁，而是把實際值標示在座標軸邊緣。

### 斷線用電量分攤

![斷線用電量分攤：推估值加總等於電錶實際計量](docs/screenshots/12-outage-allocation.png)

斷線期間電錶仍在計量，恢復後第一筆讀數減去斷線前最後一筆，就是整段斷線的真實用電量。自動推估會把這個總量分到每個區間：形狀參考同類日（分攤 4 個區間以內用線性內插），總和等於電錶讀數差。

- 斷線期間若已有人工填寫的值，會保留並從總量扣除。
- 換表、電度倒退、總量超過額定，或斷線尚未恢復時，沒有可信的總量，改用原本的推估方式。
- 補傳資料只填回一部分斷線時，自動分攤過的其餘區間會重新開放，再執行一次自動推估即可。
- 這項功能加入前就推估好的區間不會自動改變；選取整段斷線後按「依電錶總量分攤」即可更新。
- 只適用於 kWh；kW 沒有累積讀數，仍依線性內插或同類日平均。

### 總分錶平衡

![總分錶平衡：分錶加總大於總錶，指出可能的電錶](docs/screenshots/14-balance.png)

「VEE 覆核」左側的「總分錶平衡」每天比較總錶與分錶加總，找出單看一顆電錶看不出的問題，例如 CT 倍率設錯、分錶漏接。

- 未計量比例＝（總錶 − 分錶加總）÷ 總錶。偏離平常超過 3 個百分點，或分錶加總超過總錶 2% 以上，就列為待確認。平日與假日各有自己的平常比例，假日依行事曆。
- 只比對每顆電錶都有數值的時段；一天可比對的時段不到 85% 就不判斷，斷線不會被當成不平衡。
- 如果某一顆電錶的用電量變化剛好能解釋差額，會指出那顆電錶與倍數。這是推測，仍要到現場確認。
- 處理方式有三種：到曲線上修正讀數（修正後自動消失）、說明原因（資料再改變時會重新列出），或從某一天起改用新的基準（例如新增分錶、加裝太陽能）。後兩者會記錄人員與時間，可以撤銷。
- 月報會提醒當月還有幾天未確認，但不會擋下送審。
- 需要電錶主檔的 `parent_meter_id`。如果匯入的資料從第一天起就有錯，只有分錶加總大於總錶時才抓得到；緩慢的偏移也抓不到。

### 電費試算

![電費試算：基本電費、流動電費、超約附加費與兩種方案比較](docs/screenshots/15-bill-estimate.png)

月報會依台電高壓時間電價（114 年 10 月 1 日起實施），估計每顆總錶當月的電費，並列出每個項目的數量、單價與金額，也會放進 Excel 的「電費試算」工作表。

- 契約在「設定 → 台電契約」設定：二段式或三段式（尖峰時間固定）、各種契約容量、功率因數與電價調整係數。沒設定時，先假設為三段式、契約容量等於當月最高需量，並標明是假設。
- 超約附加費：各時段分別比較，同一個超約瓩數只計一次，10% 以內 2 倍、超過部分 3 倍，沒有功率因數折扣。
- 台電離峰日不等於辦公日曆的假日（補假不算離峰日），目前內建 2026 與 2027 年。
- 這是估計值：以日曆月代替抄表期間，跨夏月的月份按天數比例計算，沒有數值的時段不計入。
- 尚未支援：低壓、特高壓、表燈，以及尖峰時間可變動方案。

**電價來源**：台電網站不接受自動下載，單價、時段與離峰日取自轉載台電資料的公開網頁，並互相核對；使用前請對照[台電公告](https://www.taipower.com.tw/media/05klpxyd/1140930_114%E5%B9%B410%E6%9C%88%E9%9B%BB%E5%83%B9%E5%85%AC%E5%91%8A.pdf)。電價調整時，在 `backend/app/billing/tariffs.py` 最前面加一筆新的 `Tariff`，並每年補上離峰日。

### 深色模式
![深色模式：總錶通訊中斷以同類日平均補值](docs/screenshots/04-dark-mode.png)

總錶通訊中斷 2 小時：灰色虛線是恢復當下約 4 倍的脈衝尖峰（原始資料），橘色是以同類日平均補上的推估值。

## 開始使用：首次設定引導

![設定引導：選出總錶與分錶後，立刻告訴你分錶加總是否合理](docs/screenshots/16-setup-guide.png)

第一次登入會直接打開「開始使用」分頁，依序完成四個步驟；全部完成或略過後，分頁會自動收起，之後可從「設定」重新打開。

1. **匯入資料**：上傳讀值檔（CSV 或 Excel），先確認電錶數與日期，再匯入。會取代模擬資料。
2. **設定電錶**：選出總錶與每顆電錶的上層，並填額定 kW。儲存後立刻顯示分錶加總約為總錶的百分之幾。
3. **填寫台電契約**：電費試算使用。
4. **匯入假日**：資料涵蓋的每一年都要有行事曆。

第 2 到 4 步只有管理員能設定，也可以先略過。CSV 可以是 UTF-8 或 Big5 編碼。

### 欄位對應

![欄位對應：系統先猜每一欄的用途，再由使用者確認](docs/screenshots/17-column-mapping.png)

讀值檔的欄位不必和範例一樣。選好檔案後，系統會依欄名與內容猜每一欄的用途，猜不出來的會標示出來請你選；「開始使用」和「資料體檢」都可以用。匯入過的設定會記住，下次上傳欄位相同的檔案就直接沿用。

- 支援四種排法：每列一筆並註明量測項目、每種讀數一欄、每顆電錶一欄，以及只有一顆電錶的檔案。
- 日期和時刻可以分成兩欄；接受民國年、上午／下午、24:00，以及月/日/年或日/月/年。日期順序無法判斷時會請你選。
- 標題列上方可以有說明文字，標題下方可以有單位列；分隔符號可以是逗號、分號或 Tab。
- 「每 15 分鐘用電量」會乘以 4 換算成平均 kW 再匯入，因此不能和同一顆電錶的 kW 一起匯入；資料不是 15 分鐘一筆時會拒收。
- kW 與用電量的時間如果標示的是區間開始，可以選「開始」，系統會往後移 15 分鐘。
- 尚未支援：kWh 與 kW 以外的單位，以及電錶主檔的欄位對應（可以改在「設定電錶」填寫）。

### Excel 檔

![直接上傳 Excel 檔：選擇工作表，再確認欄位](docs/screenshots/18-excel-upload.png)

讀值檔和電錶主檔都可以直接上傳 `.xlsx` 或舊版 `.xls`（上限 50 MB），後續流程和 CSV 完全相同。

- 有多個工作表時，會先選第一個有讀值的工作表，也可以自己改選。一次讀一個工作表；欄位相同的其他工作表會沿用設定。
- 日期格、時間格、合併的標題儲存格都能讀。公式以 Excel 上次儲存的結果為準。
- 有密碼保護的檔案要先移除密碼。副檔名是 `.xls`、內容其實是網頁的檔案，要先用 Excel 開啟並另存成 `.xlsx`。
- 往下合併的電錶名稱只有第一列讀得到，其他列會列為「缺少電錶編號」。

## 自動匯入與通知

![自動匯入與通知：資料夾、收件人、最近處理的檔案與通知](docs/screenshots/19-automation.png)

在「設定 → 自動匯入與通知」開啟後，後端每 20 秒檢查一次匯入資料夾。檔案停止變動後才會匯入，成功的移到 `done/`，不能匯入的移到 `failed/`，檔名前面會加上處理時間。

- **資料夾**：預設是 `backend/data/inbox`，用環境變數 `EMS_IMPORT_DIR` 更改（Docker 見 [deploy/README.md](deploy/README.md)）。為了安全，畫面上不能改路徑。`done/` 不會自動清除。
- **只匯入不需要猜的檔案**：欄位要和文件的格式，或之前手動匯入過的檔案相同，並沿用當時的欄位對應與時區。新的格式請先手動匯入一次；目前還是模擬資料時也不會自動匯入。
- Excel 檔會匯入所有有讀值的工作表；只要有一張的欄位不認得，整個檔案都不匯入。
- **會通知的狀況**：檔案無法匯入、自動匯入後出現新異常（含缺值、與原資料不一致、新增電錶）、某顆電錶超過設定時間沒有新資料，以及之後恢復。
- 同一個狀況只通知一次，期間內的狀況合併成一封。寄信失敗時每 15 分鐘重試，原因會顯示在設定頁；超過 3 天還沒寄出的不再寄。
- 手動匯入不寄信。總分錶不平衡目前也不會寄信，請看「總分錶平衡」。

**寄信主機**用環境變數設定，修改後要重新啟動後端。沒有設定時只在設定頁留下紀錄。

| 變數 | 說明 |
|---|---|
| `EMS_SMTP_HOST` | 寄信主機，例如 `smtp.gmail.com` |
| `EMS_SMTP_SECURITY` | `starttls`（預設）、`ssl` 或 `none` |
| `EMS_SMTP_PORT` | 預設依加密方式為 587、465 或 25 |
| `EMS_SMTP_USER`、`EMS_SMTP_PASSWORD` | 登入帳號密碼；Gmail 要用[應用程式密碼](https://support.google.com/accounts/answer/185833) |
| `EMS_MAIL_FROM` | 寄件人，沒填就用登入帳號 |

## 資料體檢（Health Check）

頂部切換到「資料體檢」分頁：上傳從 EMS 匯出的讀值檔（CSV 或 Excel，可附電錶主檔），系統用同一套 VEE 驗證規則做**唯讀診斷**。看完結果後，可以再按「匯入 VEE」把同一份資料放進覆核後台。

- **電錶評分**：每顆錶、每個指標的到達率、可用率、最長斷線，評為 ● 健康 / ◆ 注意 / ▲ 異常，並列出原因。
- **每日異常熱力圖**：電錶 × 日期，一眼看出哪顆錶、哪幾天有問題。
- **總錶與分錶平衡**：每日（總錶 − Σ分錶）÷ 總錶，只比對所有電錶同時有效的時段，偏離基準 ±3 個百分點即標記。
- **用電量跳變**：每日用電量突然變成數倍（疑似 CT 倍率或單位變更）。
- **異常事件與可能原因**：例如「疑似暫存器溢位，可依上限自動修正」「數值約為平常的 1000 倍，疑似單位錯誤」「資料列存在但格式錯誤被拒收」。
- **匯入品質**：格式錯誤、重複資料、時間偏移的統計與範例資料列。
- 結果可匯出 CSV，並保存在歷史紀錄中（重置 VEE Mock 資料不會刪除）。

### 體檢總覽
![資料體檢總覽：KPI 與電錶評分](docs/screenshots/05-health-overview.png)

左側上傳 CSV，或用模擬資料一鍵體檢（圖中已展開「答案卷」，列出模擬資料埋入的問題）。右側頂部是整體 KPI：10 顆電錶中 3 顆異常、5 顆注意、2 顆健康。電錶評分依嚴重度排序，每顆錶的 kWh 與 kW 分別評等，並寫出判定原因，例如 HVAC-2「2026-12-09 起用電量跳變為 2.0 倍（疑似倍率或單位變更）」、PLUG-1「最長斷線 2 天 12 小時」。

### 異常熱力圖與總分錶平衡
![每日異常熱力圖、總分錶平衡、用電量跳變、匯入品質](docs/screenshots/06-health-heatmap.png)

- **熱力圖**：每格是一顆電錶的一個指標在一天中，異常區間所佔比例，顏色越深越嚴重。PLUG-1 長期斷斷續續、PUMP-1 從 12/14 起整排深色（單位錯誤），一眼可見。
- **總錶與分錶平衡**：平常未計量比例穩定在約 6%，12/08 起掉到負值，對應 HVAC-2 的 CT 倍率錯誤（分錶灌水 2 倍）；紅色三角形為偏離基準 ±3 個百分點的日子，空白處是資料不足無法比對的日子。
- **用電量跳變**與**匯入品質**：列出疑似倍率變更的電錶，以及重複、時間偏移、格式錯誤的資料列數。

### 異常事件與可能原因
![異常事件清單與可能原因](docs/screenshots/07-health-events.png)

每個連續的異常區間列為一筆事件，可依電錶與異常類型篩選，並附上可能原因，例如區分「疑似暫存器溢位，可依上限自動修正」與「疑似換表，請找換表工單的拆表讀數」，或指出某段缺值其實是「有資料列但格式錯誤被拒收」。

**沒有資料可以先用模擬資料**：左側可直接「一鍵產生並體檢」，或下載模擬 CSV 後走一次上傳流程。模擬資料含 10 顆電錶，其中 8 顆各埋一種問題（溢位、換表、CT 倍率錯誤、凍結值、長期斷線、單位錯誤、重複與時間偏移、格式錯誤），附「答案卷」可對照。

**讀值 CSV 格式**（欄位不同時，可以用[欄位對應](#欄位對應)指定；欄名不分大小寫，也接受 time / meter / metric / reading）：
```csv
timestamp,meter_id,metric_type,value
2026-11-20 00:15:00,MAIN-A,kWh_import,3482931.5
2026-11-20 00:15:00,MAIN-A,kW_demand,84.2
```
`metric_type` 為 `kWh_import`（累積電度）或 `kW_demand`；時間可帶時區（`+08:00`、`Z`），沒帶時以畫面上選擇的時區解讀。

**電錶主檔 CSV**（選填；提供後才會檢查超過額定與總分錶平衡）：
```csv
meter_id,name,max_rated_kw,parent_meter_id,is_main_meter,register_max
```

### 匯入 VEE 覆核

![體檢後匯入 VEE](docs/screenshots/08-import-vee.png)

在體檢結果頂部按「匯入 VEE」，同一份 CSV 會寫入 `telemetry_raw` 並立即驗證，之後就能在「VEE 覆核」處理異常。

- **第一次匯入會清除模擬資料**（含模擬資料上的編輯與稽核紀錄），畫面會先請你確認；之後的匯入都是累加。
- **相同的讀值會略過**，重複匯入同一個檔案不會改變任何資料。
- **補傳資料**：補到的缺值會取代「未解決」與「系統自動推估」的值，並寫入稽核（`AUTO_BACKFILL`）。人工編輯過、或原本就正常的值不會被覆蓋，不一致時會放進「補傳比對」。
- **沒有電錶主檔也能匯入**，但沒有額定功率的電錶會略過「超過額定」檢查。
- 體檢時上傳的 CSV 會壓縮保存在 `healthcheck_sources`，刪除該筆體檢紀錄時一併刪除。舊版建立的體檢紀錄沒有保存檔案，需重新上傳才能匯入。
- 有匯入資料時，「重置 Mock 資料」會額外警告；API 需帶 `force=true` 才會刪除。

### 補傳比對

![補傳比對：逐筆比較現有的值與補傳的值](docs/screenshots/09-conflicts.png)

補傳資料和現有的值不一致時，系統先保留現有的值，並在「補傳比對」分頁列出兩邊的數值、差異，以及補傳資料本身的疑慮（例如超過額定）。

- 可以逐筆、整段或全部選取，再選「保留現有的值」或「採用補傳的值」，備註必填。
- 採用時會改寫生效值並寫入稽核（`BACKFILL_ADOPTED`）；保留時只記下決定的人、時間與原因。
- 決定保留後，再匯入相同的讀值不會重複詢問；讀值又變動時才會再問一次。
- 直接在圖上編輯該區間，也會一併結案。
- kWh 是累積電度的差值，一筆讀值更正會讓相鄰兩個區間一增一減，請一起決定，總電量才會對得上。

### 月報與匯出

![月報：各電錶用電量、讀數差核對與每日用電圖](docs/screenshots/10-monthly-report.png)

「月報與匯出」分頁用整理後的資料計算每個月的用電量，三種角色都可以使用。

- 月報可下載 Excel（摘要、每日用電、異常統計、人工處理，有電費試算時再加一張），或用瀏覽器列印／存成 PDF。
- 用電量分成實測、推估、人工編輯三種來源。未處理的異常**不計入**，並列出區間數。
- 月份尚未結束、有電錶的資料沒有涵蓋整個月、有未處理的異常或待比對的補傳資料時，月報會標示「暫定」和原因。
- 「與讀數差異」用原始電表讀數的首尾差核對。換表、電度倒退、讀數異常跳升（例如單位改變）或邊界剛好缺讀數時無法核對，會寫明原因。
- 合計只加最上層電錶，分錶不重複計算。
- 每個區間以**結束時間**標示（UTC+8），所以每月 1 日 00:00 那一筆屬於前一個月。
- CSV 每 15 分鐘一列，附狀態與異常標記。`kWh_interval` 是該區間的用電量，不是電表的累積讀數；未處理的異常會列出，但數值留空。
- 還沒送審的月報每次都依目前的資料重新計算。

### 月結鎖定

![月結：由一人送審、另一人核准後鎖定](docs/screenshots/11-month-closing.png)

在月報頁送審，由**另一個人**核准後，該月的數字和資料就鎖定。

| 動作 | 誰可以做 | 結果 |
|---|---|---|
| 送審 | 操作員、管理員 | 保存當下的月報，資料立即凍結 |
| 核准 / 退回 | 送審者以外的操作員、管理員（管理員也不能核准自己的送審） | 鎖定並編上版本號 / 恢復可修改 |
| 撤回 | 送審者本人、管理員 | 恢復可修改 |
| 解鎖 | 管理員，原因必填 | 恢復可修改，需重新送審與核准 |

- 月份結束、異常都已處理、補傳資料都已比對，才能送審。有電錶的資料沒有涵蓋整個月時，備註必填。
- 凍結期間，編輯、推估、驗證、匯入與採用補傳資料都不能改變該月的生效值。
- 凍結後才收到的讀值會保存，並在月報標示筆數，但不計入。與現有值不一致的會列入「補傳比對」，解鎖後才能採用；新增的區間在解鎖後重新「執行驗證」即可補上。
- 解鎖後，核准過的版本仍保留，可隨時下載該版 Excel。每個動作也會寫入唯寫不可變的 `security_log`。
- 重置資料，或首次匯入取代模擬資料時，月結紀錄會一併刪除。

## 設定：電錶、規則、契約與行事曆

![設定：變更前先預覽影響](docs/screenshots/13-rules-calendar.png)

所有人都能查看「設定」分頁，只有管理員可以修改。電錶的名稱、上層電錶與額定功率也在這裡改；之後匯入的電錶主檔若有空白欄位，不會蓋掉這裡填的內容。

**各電錶的規則：** 額定 kW、凍結值筆數（0 表示不檢查，適合夜間不用電的充電樁這類電錶）、斷線後的尖峰倍數、kWh 容許倍數、線性內插上限。留空就用預設值。

- 儲存前可以先「預覽影響」，看有多少區間會變成異常或恢復原始值。
- 儲存後會重新判斷這顆電錶的現有資料，並寫入稽核（`REVALIDATE`）。人工決定過、補傳比對中或決定保留，以及已月結的區間不會改變。
- 資料體檢會對同編號的電錶套用相同的凍結、尖峰與容許倍數。
- 匯入的電錶主檔若有不同的額定功率，會以主檔為準並提出提醒。

**假日行事曆：** 可以匯入[人事行政總處的辦公日曆表](https://data.gov.tw/dataset/14718)（CSV 一般版），或單獨新增廠休、補班日。

- 同類日推估用放假日對放假日、上班日對上班日。
- 匯入會取代檔案涵蓋期間的設定。重置資料不會刪除行事曆。
- 修改行事曆不會自動改變已推估的值，需要時請重新套用同類日平均。

## 登入與權限

所有頁面與 API 都需要登入（只有 `/api/health` 例外）。稽核紀錄的操作人由登入身分決定，前端無法指定。

| 角色 | 可以做的事 |
|---|---|
| 檢視 `viewer` | 看資料、異常、體檢結果與稽核紀錄 |
| 操作 `operator` | 另外可以體檢、匯入、驗證、推估、編輯、補傳比對、處理總分錶不平衡，以及月結送審與核准 |
| 管理員 `admin` | 另外可以管理使用者、修改設定、解鎖月結、刪除體檢紀錄、重置資料 |

- 管理員在「使用者」分頁新增帳號，系統產生一次性密碼，本人第一次登入必須更換。
- 帳號只能停用、不能刪除，避免同一個帳號名稱日後換人使用，讓稽核紀錄失真。停用或重設密碼會立刻登出對方。
- 登入 12 小時後過期；同一帳號 5 分鐘內失敗 5 次會暫停登入。
- 登入、帳號變更與重置資料會寫入 `security_log`（唯寫不可變），重置 Mock 資料不會清除它。
- 密碼以 scrypt 雜湊保存，登入 cookie 為 `HttpOnly` + `SameSite=Strict`。若 HTTPS 在前方的 proxy 結束，請設定 `EMS_COOKIE_SECURE=1`。

## 官方網站

線上版：**https://geeksajen.github.io/EMS-VEE-POC/**

原始檔是 [website/index.html](website/index.html)：以這套服務為主題的一頁式公司網站，可切換繁中、簡中、英文。一個 HTML 檔加上 `website/img/` 的平台截圖（裁切自 `docs/screenshots/`），直接用瀏覽器開啟即可，不依賴前後端。功能有變動時，三種語言的「平台功能」段落要一起更新。公司名稱「VEElab」與聯絡信箱為暫定內容。

**使用手冊**：https://geeksajen.github.io/EMS-VEE-POC/manual.html ，有繁中、简中、English 三種語言，原始檔是 [manual.html](website/manual.html)、[manual-cn.html](website/manual-cn.html)、[manual-en.html](website/manual-en.html)，共用 `manual.css` 與 `manual.js`，截圖在 `website/img/manual/`。畫面或操作步驟有變動時，三種語言要一起更新。

**線上示範**：https://geeksajen.github.io/EMS-VEE-POC/demo/ 是同一套前端，但不連後端：

- [backend/demo_snapshot.py](backend/demo_snapshot.py) 用模擬資料走一次月結流程（11 月已鎖定，12 月處理到一半），把 API 的回應存成檔案；[frontend/src/demo.ts](frontend/src/demo.ts) 改讀這些檔案。日期固定在 2026 年 12 月 15 日，每次產生的內容都相同。
- 可以瀏覽所有分頁、用模擬資料體檢、下載月報 Excel。上傳、修改和其他下載會顯示這是示範版。
- `website/demo/` 由 GitHub Actions 產生，不提交到 git。**新增或修改前端會用到的查詢 API 時，要一起加進 `demo_snapshot.py`**，否則示範版讀不到。
- 示範程式只在 `--mode demo` 時編進去，正式版不受影響。

修改 `website/`、`frontend/` 或 `backend/` 並推上 `main` 後，GitHub Actions（[.github/workflows/pages.yml](.github/workflows/pages.yml)）會自動重新產生示範並部署到 GitHub Pages。

POC 的後台介面與網站共用同一套視覺：Sofia Sans Condensed + Instrument Sans 字體、暖白 / 墨黑 / 深咖啡黑底色、朱紅 `#ff4a1c` 品牌色。圖表的資料狀態色（藍 / 橘 / 紫 / 紅）維持不變。

## 技術 Wiki

[GitHub Wiki](https://github.com/geeksajen/EMS-VEE-POC/wiki) 說明資料清洗的原理與程式架構，原始檔在 [wiki/](wiki/Home.md)。修改 `wiki/` 並推上 `main` 後，GitHub Actions（[.github/workflows/wiki.yml](.github/workflows/wiki.yml)）會自動發布到 GitHub Wiki。請不要直接在 GitHub Wiki 上修改，下次發布時會被覆蓋。詳見 [wiki/Home.md](wiki/Home.md#如何發布到-github-wiki)。

## 專案結構

```
ems-vee-poc/
├── backend/                      FastAPI + SQLAlchemy（開發用 SQLite，部署用 PostgreSQL）
│   ├── requirements.txt
│   ├── seed_data.py              Mock 資料產生器（3 顆電錶 × 7 天 × 15 分鐘 + 埋入異常）
│   ├── manage_users.py           列出帳號、重設密碼
│   ├── demo_snapshot.py          產生官網線上示範的資料
│   ├── schema_postgres.sql       核心資料表的 TimescaleDB 設計參考（不會被執行）
│   ├── migrations/               資料庫結構的升級檔（Alembic）
│   ├── app/
│   │   ├── main.py               FastAPI 入口（升級資料庫、首次啟動自動 seed + 驗證）
│   │   ├── api.py                覆核後台的 REST API
│   │   ├── models.py             資料表 + 不可變 trigger
│   │   ├── migrate.py            啟動時升級資料庫結構
│   │   ├── quality.py            quality_code bitmask、狀態、reason codes
│   │   ├── config.py             VEE 規則的預設值與環境變數
│   │   ├── settings.py           各電錶規則與假日行事曆
│   │   ├── setup.py              首次設定引導、電錶主檔
│   │   ├── conflicts.py          補傳比對
│   │   ├── balance.py            總分錶平衡的 API
│   │   ├── auth/                 登入、角色與使用者管理
│   │   ├── healthcheck/          欄位對應、Excel、資料體檢、匯入
│   │   ├── automation/           監看匯入資料夾、通知與寄信
│   │   ├── reports/              月報、月結、Excel 與 CSV 匯出
│   │   ├── billing/              台電契約與電費試算
│   │   └── vee/
│   │       ├── series.py         時間網格、kWh 累積值 → 區間電量
│   │       ├── rules.py          各電錶門檻（預設值 + 個別設定）
│   │       ├── day_types.py      上班日與放假日
│   │       ├── validation.py     V：缺值 / 負差分 / 尖峰 / 凍結 / 超額定，以及補傳與規則變更後的重新驗證
│   │       ├── estimation.py     E：線性內插、同類日平均
│   │       ├── allocation.py     E：斷線期間依電錶總量分攤
│   │       ├── editing.py        E：核准原始值、重新推估、手動覆寫 / 係數
│   │       ├── balance.py        總分錶平衡
│   │       ├── freeze.py         擋下對已月結月份的修改
│   │       ├── ledger.py         唯一修改 golden record 的路徑（版本 +1、寫稽核）
│   │       └── reporting.py      KPI、異常佇列
│   ├── tests/                    自動測試
│   └── data/                     SQLite 檔與預設匯入資料夾（自動產生）
├── frontend/                     React + TypeScript + Vite + Tailwind v4 + ECharts
│   └── src/
│       ├── App.tsx               分頁與 VEE 覆核
│       ├── demo.ts DemoFrame.tsx 官網線上示範（只在 demo 模式使用）
│       ├── components/           異常佇列、時序圖、編輯、稽核、總分錶平衡、補傳比對
│       └── setup/ health/ report/ settings/ auth/   其他分頁
├── website/                      官方網站、使用手冊與線上示範
├── wiki/                         技術 Wiki 的原始檔
├── docs/screenshots/             README 的截圖
├── deploy/                       部署、備份與還原
└── compose.yaml                  整套服務的 Docker Compose 設定
```

## 本機啟動

需求：Python 3.10+、Node.js 18+。開兩個終端機：

**Terminal 1 — Backend（PowerShell）**
```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1          # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
uvicorn app.main:app --reload --port 8000
```
首次啟動若資料庫是空的，會自動產生 Mock 資料並執行驗證，同時建立管理員帳號 `admin`，**一次性密碼會印在 backend 的終端機**（也可先用環境變數 `EMS_ADMIN_PASSWORD` 指定，至少 10 個字元）。API 文件：http://127.0.0.1:8000/docs

**Terminal 2 — Frontend**
```powershell
cd frontend
npm install
npm run dev
```
打開 http://localhost:5173 ，用 `admin` 登入後會要求換成自己的密碼。

### 其他指令
```powershell
# (backend/) 重新產生資料 + 驗證（加 --estimate 一併自動推估）
python seed_data.py
python seed_data.py --estimate

# (backend/) 忘記密碼：重設並印出新的一次性密碼
python manage_users.py list
python manage_users.py reset-password admin

# (backend/) 測試
python -m unittest discover -s tests -v

# 在本機產生線上示範，再用 http://localhost:8080/demo/ 開啟
cd frontend; npm run build:demo
cd ../backend; pip install -r requirements-demo.txt; python demo_snapshot.py ../website/demo/data
python -m http.server 8080 -d ../website

# (backend/) 在 PostgreSQL 上跑同一套測試（會清空該資料庫，請用專用的測試資料庫）
EMS_TEST_DATABASE_URL=postgresql+psycopg://user:pass@localhost/ems_test python -m unittest discover -s tests
```

## 部署（Docker + PostgreSQL）

本機開發使用 SQLite。要給別人試用時，用 `docker compose up -d --build` 啟動 PostgreSQL、後端與前端（含自動 HTTPS），步驟、備份與還原見 [deploy/README.md](deploy/README.md)。沒有主機也沒有網域時，同一份說明裡有一行指令放上 Google Cloud 的做法。

### 修改資料表結構

後端每次啟動都會把資料庫升級到目前程式需要的版本（[backend/app/migrate.py](backend/app/migrate.py)）。修改 `models.py` 的資料表後，要一起加上升級檔：

```powershell
# (backend/) 資料庫需先升級到最新版（啟動一次後端即可）
alembic revision --autogenerate --rev-id 0009 -m "說明"   # 用下一個編號
```

產生的檔案在 `backend/migrations/versions/`，請檢查內容後一起提交；已經發佈的升級檔不要再修改。忘記加的話，`tests/test_migrations.py` 會失敗。沒有降版功能，要退回請還原備份。

## 建議試用流程
1. 登入後會先打開「開始使用」；要先用模擬資料試用，請切到「VEE 覆核」。頂部 KPI 顯示 **7 件待處理異常**、完整率 98.71%。
2. 左側佇列點「凍結值」事件 → 圖表聚焦前後 24 小時並自動選取該區間 → 底部按「套用同類日平均」→ 填寫 reason / 備註送出。
3. 點 HVAC「超過額定」事件 → 「核准原始值」，reason 選 `INRUSH_EVENT`（真實湧流），狀態回到 `RAW_VALID`。
4. 開「框選」在圖上拖曳任意區間 →「手動修改數值」→ 乘上係數 0.8（CT 倍率修正）。
5. 按「執行自動推估」處理其餘事件 → 佇列轉為橘色「推估」事件。
6. 「查看歷史」打開稽核時間軸，每次操作一張卡片，可展開逐點明細、跳回圖上。

## 設計重點

### 資料表
| 表 | 性質 | 說明 |
|---|---|---|
| `telemetry_raw` | **唯寫不可變** | 原樣保存收到的讀值（kWh 為累積電度暫存器）。SQLite 與 PostgreSQL 都以 trigger 擋下任何修改；重送資料以新的 `ingested_at` 追加，最新一筆生效。 |
| `telemetry_effective` | Golden Record | 每個 (電錶, 指標, 15 分鐘) 恰好一列，**包含沒收到資料的區間**。`FAILED_UNRESOLVED` 時 `value = NULL`，可疑值絕不冒充可用資料。每次變更 `version + 1`。 |
| `telemetry_audit_log` | **唯寫不可變** | 每一次對 effective 的變更寫一列（舊值/新值/舊狀態/新狀態/reason/comment/actor/version），同一次操作共用 `batch_id`。 |
| `backfill_conflicts` | 待決定事項 | 補傳資料與現有值不一致的區間，以及最後的決定、決定的人與原因。 |
| `data_imports` | 匯入紀錄 | 每次匯入一列：來源、操作人員、結果統計。沒有任何紀錄時代表目前是模擬資料。 |
| `automation_settings`、`auto_import_files`、`alerts` | 自動匯入 | 設定、處理過的檔案，以及要通知的狀況與寄出時間。重置資料不會清除。 |
| `month_closings` | 月結紀錄 | 每次送審一列，含當時的月報、版本、送審與核准的人。 |
| `balance_notes` | 總分錶平衡 | 人員對不平衡的說明或新基準，只能撤銷、不能刪除。 |
| `billing_contracts`、`meter_rules`、`calendar_days` | 設定 | 台電契約、各電錶的規則、假日行事曆。重置資料不會清除行事曆。 |
| `healthcheck_runs`、`healthcheck_sources` | 體檢 | 體檢結果與壓縮保存的上傳檔案。重置資料不會清除。 |
| `users`、`auth_sessions`、`security_log` | 帳號 | 帳號、登入狀態，以及**唯寫不可變**的安全紀錄。 |
| `setup_skips` | 設定引導 | 略過的步驟。 |
| `meters` | 主檔 | `max_rated_kw`（可為空，代表額定未知）、`is_main_meter`、`parent_meter_id`、`ct_ratio`。 |

所有時間以 UTC 儲存；負載曲線與平日/假日判斷用站點當地時間（+08:00）。主鍵以 `time` 為首、便於日後轉成 TimescaleDB hypertable，設計參考見 [backend/schema_postgres.sql](backend/schema_postgres.sql)。

### kWh 的處理（ETL 正規化）
電錶回報的是**累積電度**；ETL 在 effective 表中存的是**區間電量**（kWh / 15 min = 本次讀值 − 上一筆讀值），因為推估與計費都需要區間量。原始累積值仍完整保留在 raw 表，圖表 tooltip 會同時顯示。這也讓斷線恢復的「脈衝尖峰」自然出現：恢復後第一筆差分包含整段斷線期間累積的電量。

### quality_code（bitmask）
| bit | 名稱 | | bit | 名稱 |
|---|---|---|---|---|
| 0x0001 | MISSING | | 0x0100 | EST_LINEAR |
| 0x0002 | NEGATIVE_DELTA | | 0x0200 | EST_LIKE_DAY |
| 0x0004 | SPIKE | | 0x0400 | MANUAL_OVERRIDE |
| 0x0008 | FLATLINE | | 0x0800 | MANUAL_ACCEPT |
| 0x0010 | OUT_OF_RANGE | | 0x1000 | MANUAL_SCALED |
| | | | 0x2000 | EST_ALLOCATED |

低位元組＝「為什麼可疑」（推估/編輯後仍保留），高位元組＝「做了什麼處理」。

### VEE 規則（預設值在 [backend/app/config.py](backend/app/config.py)）
以下是預設門檻，可以在「設定」為每顆電錶調整。

| 規則 | 條件 |
|---|---|
| MISSING | 預期區間沒有讀值 |
| NEGATIVE_DELTA | kWh 區間差分 < 0（換表 / 歸零） |
| OUT_OF_RANGE | kW > `max_rated_kw` 或 < 0；kWh 區間量 > 額定 × 0.25h × 1.05 |
| FLATLINE | 連續 ≥ 8 筆（2h）完全相同的非零 kW，或 kWh 連續 8 筆都沒有增加 |
| SPIKE | 斷線後第一筆：kW > 2.5 × 斷線前 8 筆中位數；kWh 一律標記（差分跨越多個區間） |
| 斷線分攤 | kWh 斷線且前後讀數差可信 → 把讀數差分到各區間，形狀依下列推估方式 |
| 推估方式 | 連續 ≤ 4 筆（1h）且前後有可用值 → 線性內插；否則 → 同類日（上班日/放假日，依行事曆）同時段平均，最多 5 天，只取 RAW_VALID/EDITED 當參考（不拿推估值推估） |

驗證是**增量且冪等**的：只為還沒有 effective 列的區間建立資料，重跑不會覆蓋人工編輯。既有區間只在匯入補傳資料或修改電錶規則時重新判斷，同樣不會覆蓋人工決定。

### 埋入的異常（seed_data.py）
| 電錶 | 指標 | 異常 | 長度 |
|---|---|---|---|
| MTR-HVAC-02 | kWh | 換表，累積值歸零（負差分） | 1 |
| MTR-MAIN-01 | kW + kWh | 通訊中斷 2h + 恢復尖峰（kW × 4） | 9 |
| MTR-LIGHT-03 | kW | 凍結值 6h（非零） | 24 |
| MTR-HVAC-02 | kW | 超過額定 250 kW | 4 |
| MTR-LIGHT-03 | kW + kWh | 短暫斷線 30 分（kW 用線性內插，kWh 依電錶總量分攤） | 2 / 3 |

## API 一覽
| Method | Path | 說明 |
|---|---|---|
| POST | `/api/auth/login`、`/api/auth/logout`、`/api/auth/password` | 登入、登出、變更密碼 |
| GET | `/api/health` | 服務是否正常（唯一不需登入的查詢） |
| GET | `/api/auth/me` | 目前登入的帳號 |
| GET / POST / PATCH | `/api/users`、`/api/users/{username}` | 使用者管理（管理員） |
| POST | `/api/users/{username}/password` | 重設密碼（管理員） |
| GET | `/api/security-log` | 帳號活動紀錄（管理員） |
| GET / PUT | `/api/meters` | 電錶清單／一次儲存多顆電錶的名稱、上層與額定 kW（管理員） |
| GET | `/api/setup` | 首次設定引導：每一步是否完成、還缺什麼 |
| POST / DELETE | `/api/setup/{step}/skip` | 略過步驟、取消略過（管理員） |
| GET / PUT / DELETE | `/api/contracts`、`/api/contracts/{meter_id}` | 各總錶的台電契約（修改限管理員） |
| GET | `/api/balance` | 每日總分錶平衡與待確認事件 |
| POST | `/api/balance/notes`、`/api/balance/notes/{note_id}/revoke` | 說明原因或改用新基準、撤銷 |
| GET | `/api/meta` | 狀態、reason codes、quality flags、規則參數 |
| GET | `/api/kpi?meter_id=` | 完整率 / 推估佔比 / 未解決數 |
| GET | `/api/exceptions?meter_id=&metric_type=&anomaly=&status=` | 異常事件（連續區間合併） |
| GET | `/api/telemetry?meter_id=&metric_type=` | raw + effective 對照序列 |
| GET | `/api/audit?meter_id=&metric_type=&start=&end=` | 稽核紀錄 |
| POST | `/api/vee/validate` | 執行驗證（增量） |
| POST | `/api/vee/estimate` | 自動推估所有未解決區間 |
| POST | `/api/edits` | 人工編輯（`ACCEPT_RAW` / `ESTIMATE_LINEAR` / `ESTIMATE_LIKE_DAY` / `ESTIMATE_ALLOCATE` / `MANUAL_OVERRIDE`），`reason_code` + `comment` 必填 |
| GET | `/api/conflicts?resolved=false` | 補傳不一致的區間（待處理 / 已處理） |
| POST | `/api/conflicts/resolve` | 決定保留（`KEEP`）或採用（`ADOPT`），`comment` 必填 |
| GET | `/api/rules` | 各電錶的規則與預設值 |
| POST / PUT | `/api/rules/{meter_id}/preview`、`/api/rules/{meter_id}` | 預覽影響、儲存並重新判斷（管理員） |
| GET / PUT / DELETE | `/api/calendar`、`/api/calendar/{day}` | 假日行事曆（修改限管理員） |
| POST | `/api/calendar/import` | 匯入辦公日曆表 CSV（管理員） |
| GET | `/api/reports/months` | 有資料的月份 |
| GET | `/api/reports/monthly?month=YYYY-MM` | 月報與月結狀態 |
| GET | `/api/reports/monthly.xlsx?month=YYYY-MM&closing_id=` | 月報 Excel（`closing_id` 可指定過去核准的版本） |
| POST | `/api/closings` | 月結送審 |
| POST | `/api/closings/{closing_id}/{approve\|reject\|withdraw\|reopen}` | 核准、退回、撤回、解鎖 |
| GET | `/api/export/telemetry.csv?start=&end=&meter_id=&metric_type=` | 匯出整理後的資料（日期含起訖日） |
| GET | `/api/workspace` | 目前是模擬資料或匯入資料，以及匯入紀錄 |
| GET / PUT | `/api/automation` | 自動匯入的狀態與紀錄／修改設定（管理員） |
| POST | `/api/automation/test-mail` | 寄測試信給設定的收件人（管理員） |
| POST | `/api/healthcheck/excel?sheet=` | 把 Excel 檔的一個工作表轉成 CSV 文字，不保存；沒指定時選第一個有讀值的工作表 |
| POST | `/api/healthcheck/inspect` | 讀出 CSV 的欄位並猜測用途；欄位和之前匯入的相同時，沿用當時的設定 |
| GET / POST | `/api/healthcheck/runs` | 體檢歷史／上傳並體檢 |
| POST | `/api/healthcheck/runs/sample` | 產生模擬資料並體檢 |
| GET / DELETE | `/api/healthcheck/runs/{run_id}` | 體檢結果／刪除（管理員） |
| GET | `/api/healthcheck/sample/readings.csv`、`…/meters.csv`、`…/manifest` | 下載模擬 CSV 與答案卷 |
| POST | `/api/healthcheck/runs/{run_id}/import` | 把體檢過的 CSV 匯入 VEE 並驗證；目前是模擬資料時需帶 `replace_demo: true` |
| POST | `/api/admin/reset?auto_estimate=false&force=false` | 清空並重新產生 Mock 資料 + 驗證；有匯入資料時需帶 `force=true` |

`POST /api/edits` 範例：
```json
{
  "meter_id": "MTR-HVAC-02", "metric_type": "kW_demand",
  "start_time": "2026-12-16T06:00:00Z", "end_time": "2026-12-16T06:45:00Z",
  "action": "MANUAL_OVERRIDE", "scale_factor": 0.8, "scale_base": "RAW",
  "reason_code": "CT_RATIO_ERROR", "comment": "CT 倍率設定錯誤，依現場確認修正"
}
```

## POC 的已知簡化
- 加入登入機制之前的稽核紀錄，操作人是當時自行填寫的，無法驗證身分。
- 第二人核准只用於月結；單筆資料的修改不需要核准。
- 沒有「忘記密碼」信件或單一登入。
- 登入失敗次數記在單一程序的記憶體中，多程序部署時各自計算。
- 斷線分攤只處理 kWh，不會同步調整同時段推估的 kW。
- 「執行驗證」只處理新區間；已存在的區間只有在匯入涵蓋該電錶的資料，或修改該電錶的規則時才會重新驗證。
- 平日/假日判斷固定使用 UTC+8，匯入其他時區的資料時會提出警告。
- 規則變更不會記錄生效日期，一律套用到整段未鎖定的資料。
