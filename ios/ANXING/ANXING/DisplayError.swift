import ANXINGKit
import SwiftUI

enum AppIssue: Error {
    case googlePresentationUnavailable
    case invalidServerURL
    case sessionBusy
    case roadAccountUnavailable
    case invalidOpeningURL
}

struct DisplayError {
    let message: String
    var code: String?
    var requestID: UUID?

    init(_ error: any Error, isGoogleLogin: Bool = false, useServerMessage: Bool = false) {
        if let apiError = error as? APIError {
            code = apiError.code
            requestID = apiError.requestID
            if useServerMessage {
                message = apiError.message
                return
            }
            message = switch apiError.code {
            case "GOOGLE_TOKEN_INVALID": String(localized: "Google 登入憑證已失效，請重新登入。")
            case "ACCOUNT_DISABLED": String(localized: "此帳號已停用。")
            case "EMAIL_UNAVAILABLE": String(localized: "Google 帳號未提供已驗證 Email")
            case "ANNOUNCEMENT_LOOKS_OFFICIAL": String(localized: "公告含可能被誤認為官方警報或指示的文字。")
            case "VERSION_CONFLICT": String(localized: "資料已更新，請重新讀取後再試。")
            case "RATE_LIMITED": String(localized: "請求過於頻繁，請稍後再試。")
            case "SERVICE_UNAVAILABLE" where isGoogleLogin:
                String(localized: "伺服器尚未設定 Google 登入")
            case "SERVICE_UNAVAILABLE": String(localized: "伺服器暫時無法提供服務。")
            case "AUTH_REQUIRED", "REFRESH_INVALID": String(localized: "登入已失效，請重新登入。")
            case "SESSION_EXPIRED": String(localized: "登入已逾時，請稍後重試。")
            case "OUTSIDE_TAIPEI": String(localized: "起點不在臺北市內")
            case "NO_ROUTE": String(localized: "找不到可步行到達的場所")
            case "DESTINATION_UNAVAILABLE": String(localized: "此場所目前無法導航")
            case "EVENT_NOT_ACTIVE": String(localized: "原事件已結束，請確認目前的事件。")
            case "GPS_EDGE_MISMATCH": String(localized: "定位點離選定的路段太遠，請重新選擇路段。")
            case "GPS_FIX_INVALID": String(localized: "定位樣本已過期或精確度不足，請重新定位。")
            case "GPS_OUTSIDE_ARRIVAL_ZONE": String(localized: "定位超出報到範圍，可使用手動報到。")
            case "GPS_INSIDE_DEPARTURE_ZONE": String(localized: "定位仍在離場範圍內，可使用手動離場。")
            case "ACTIVE_PRESENCE_EXISTS": String(localized: "已在其他場所報到，請先離場。")
            case "RATING_ALREADY_SUBMITTED": String(localized: "這筆報到已經評分。")
            case "ROUTING_STATE_CHANGED", "GRAPH_VERSION_MISMATCH":
                String(localized: "導航資料已更新，請再試一次")
            default: apiError.message
            }
        } else {
            switch error {
            case AppIssue.googlePresentationUnavailable:
                message = String(localized: "目前無法開啟 Google 登入，請稍後再試。")
            case AppIssue.invalidServerURL:
                message = String(localized: "請輸入 HTTPS 網址，或使用 HTTP 的 127.0.0.1／localhost。")
            case AppIssue.sessionBusy:
                message = String(localized: "請等目前的登入操作結束再試。")
            case AppIssue.invalidOpeningURL:
                message = String(localized: "請輸入完整的公告網址。")
            case AppIssue.roadAccountUnavailable:
                message = String(localized: "無法讀取本機回報帳號，請重新登入。")
            case is GoogleSignInError:
                message = String(localized: "Google 登入未完成，請再試一次。")
            case let network as URLError:
                message = String(localized: "目前無法連線，請檢查網路與伺服器網址。")
                code = String(network.code.rawValue)
            case APIClientError.unexpectedHTTPStatus(let status):
                message = String(localized: "伺服器回應無法處理。")
                code = String(localized: "HTTP \(status)")
            case APIClientError.retryableHTTPStatus(let status, _):
                message = status == 429
                    ? String(localized: "請求過於頻繁，請稍後再試。")
                    : String(localized: "伺服器暫時無法提供服務。")
                code = String(localized: "HTTP \(status)")
            case ShelterCatalog.LoadError.pageLimitExceeded:
                message = String(localized: "無法讀取完整場所名冊，請重新整理。")
            case let location as NavigationLocation.Issue:
                message = location.message
            case OfflineStoreError.cardLimit:
                message = String(localized: "避難卡已達上限。")
            case OfflineStoreError.inactiveAccount, OfflineStoreError.cardNotFound:
                message = String(localized: "無法讀取這張避難卡。")
            case is KeychainStoreError:
                message = String(localized: "無法存取本機登入憑證。")
            default:
                message = String(localized: "操作未完成，請稍後再試。")
            }
        }
    }
}

struct ErrorMessageView: View {
    let failure: DisplayError

    var body: some View {
        ThemeBanner(tone: .danger, systemImage: "exclamationmark.triangle.fill") {
            Text(failure.message)
                .font(.subheadline.weight(.medium))
                .foregroundStyle(.primary)
            if let code = failure.code {
                Text(code)
                    .font(.caption.monospaced())
                    .foregroundStyle(Theme.danger)
            }
            if let requestID = failure.requestID {
                Text("請求識別碼 \(requestID.uuidString.lowercased())")
                    .font(.caption2.monospaced())
                    .foregroundStyle(.secondary)
                    .textSelection(.enabled)
            }
        }
        .accessibilityElement(children: .combine)
    }
}
