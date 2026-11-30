import ANXINGKit
import AuthenticationServices

@MainActor
final class GoogleWebSignIn: NSObject, ASWebAuthenticationPresentationContextProviding {
    private let anchor: ASPresentationAnchor
    private var session: ASWebAuthenticationSession?
    private var completion: CheckedContinuation<URL, any Error>?

    init(anchor: ASPresentationAnchor) {
        self.anchor = anchor
    }

    func authenticate(
        _ authorization: GoogleAuthorizationRequest, callbackScheme: String
    ) async throws -> URL {
        defer { session = nil }
        return try await withCheckedThrowingContinuation { continuation in
            completion = continuation
            let session = ASWebAuthenticationSession(
                url: authorization.authorizationURL, callbackURLScheme: callbackScheme
            ) { [weak self] callback, error in
                Task { @MainActor in
                    self?.finish(callback: callback, error: error)
                }
            }
            session.presentationContextProvider = self
            session.prefersEphemeralWebBrowserSession = true
            self.session = session
            if !session.start() {
                finish(callback: nil, error: AppIssue.googlePresentationUnavailable)
            }
        }
    }

    func presentationAnchor(for session: ASWebAuthenticationSession) -> ASPresentationAnchor { anchor }

    private func finish(callback: URL?, error: (any Error)?) {
        guard let completion else { return }
        self.completion = nil

        if (error as? ASWebAuthenticationSessionError)?.code == .canceledLogin {
            completion.resume(throwing: GoogleSignInError.cancelled)
        } else if let error {
            completion.resume(throwing: error)
        } else if let callback {
            completion.resume(returning: callback)
        } else {
            completion.resume(throwing: GoogleSignInError.invalidCallback)
        }
    }
}
