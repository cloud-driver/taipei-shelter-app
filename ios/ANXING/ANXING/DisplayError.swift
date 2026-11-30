import ANXINGKit
import SwiftUI

enum AppIssue: Error {
    case googlePresentationUnavailable
    case invalidServerURL
    case sessionBusy
}

struct DisplayError {
    let message: String
    var code: String?
    var requestID: UUID?

    init(_ error: any Error, isGoogleLogin: Bool = false) {
        if let apiError = error as? APIError {
            code = apiError.code
            requestID = apiError.requestID
            message = switch apiError.code {
            case "GOOGLE_TOKEN_INVALID": "Google 登入憑證已失效，請重新登入。"
            case "ACCOUNT_DISABLED": "此帳號已停用。"
            case "RATE_LIMITED": "請求過於頻繁，請稍後再試。"
            case "SERVICE_UNAVAILABLE" where isGoogleLogin: "伺服器尚未設定 Google 登入"
            case "SERVICE_UNAVAILABLE": "伺服器暫時無法提供服務。"
            case "AUTH_REQUIRED", "REFRESH_INVALID": "登入已失效，請重新登入。"
            case "SESSION_EXPIRED": "登入已逾時，請稍後重試。"
            default: apiError.message
            }
        } else {
            switch error {
            case AppIssue.googlePresentationUnavailable:
                message = "目前無法開啟 Google 登入，請稍後再試。"
            case AppIssue.invalidServerURL:
                message = "請輸入 HTTPS 網址，或使用 HTTP 的 127.0.0.1／localhost。"
            case AppIssue.sessionBusy:
                message = "請等目前的登入操作結束再試。"
            case is GoogleSignInError:
                message = "Google 登入未完成，請再試一次。"
            case let network as URLError:
                message = "目前無法連線，請檢查網路與伺服器網址。"
                code = String(network.code.rawValue)
            case APIClientError.unexpectedHTTPStatus(let status):
                message = "伺服器回應無法處理。"
                code = "HTTP \(status)"
            case is KeychainStoreError:
                message = "無法存取本機登入憑證。"
            default:
                message = "操作未完成，請稍後再試。"
            }
        }
    }
}

struct ErrorMessageView: View {
    let failure: DisplayError

    var body: some View {
        VStack(alignment: .leading, spacing: 4) {
            Text(failure.message)
                .font(.subheadline)
            if let code = failure.code {
                Text(code)
                    .font(.caption.monospaced())
                    .foregroundStyle(.secondary)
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
