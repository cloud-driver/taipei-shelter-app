# 安行 iOS App

用 Xcode 16 或更新版本開啟 `ios/ANXING/ANXING.xcodeproj`，選擇共享 scheme `ANXING`。App 支援 iOS 17 以上的 iPhone，從同一份專案引用本機 `ANXINGKit` 套件。

## 設定 Google 登入

1. 到 Google Cloud Console 設定 OAuth 同意畫面，再建立類型為 **iOS** 的 OAuth 用戶端，Bundle ID 填 `io.github.clouddriver.anxing`。若同意畫面仍在測試階段，將要使用的 Google 帳號加入測試使用者。
2. 將 `ios/ANXING/Config/Local.xcconfig.example` 複製成同目錄的 `Local.xcconfig`。將 Console 提供的用戶端 ID 和 iOS URL scheme 分別填入 `ANXING_GOOGLE_CLIENT_ID` 和 `ANXING_GOOGLE_URL_SCHEME`。這份設定檔已排除於版本控制。
3. 在專案根目錄設定同一個 iOS 用戶端 ID 後啟動後端。將下方的佔位文字換成自己的 ID。

   ```sh
   SHELTER_GOOGLE_CLIENT_IDS='<iOS client ID>' ./start.sh
   ```

App 透過系統瀏覽器工作階段使用 PKCE 登入，僅要求 `openid`，並將 Google ID token 交給後端驗證。後端工作階段儲存在 Keychain。

## 模擬器與預覽

選 iPhone 模擬器並執行 Debug。預設後端為 `http://127.0.0.1:8765/api/v1`。「開發設定」可測試目前輸入的網址，並顯示 API 狀態與版本。儲存不同的後端網址會清除本機工作階段。Release 從建置時的 `ANXING_API_BASE_URL` 讀取網址，預設留空。

SwiftUI 首頁預覽使用 API v0.3 範例。在根目錄執行 `ruby ios/ANXINGKit/Scripts/extract-fixtures.rb` 可重新匯出預覽與套件測試用的 JSON。

## 真機聯調

1. 在 Xcode 的「Signing & Capabilities」選擇自己的簽署團隊並選擇 iPhone。執行 Debug。
2. 在後端所在的電腦執行 `cloudflared tunnel --url http://127.0.0.1:8765`。
3. 將指令顯示的 HTTPS 網址貼到 App 的「開發設定」，格式為 `https://….trycloudflare.com/api/v1`。測試連線後儲存網址，再登入。

快速通道每次啟動會換網址，運行期間可從網際網路連入。後端的 `client_ip` 會把經此通道的請求視為來自 `127.0.0.1`，所以各裝置共用同一來源的限流額度。模擬器已用實際 Google 帳號登入成功；真機連線與真機 Keychain 行為仍待驗證。
