import CryptoKit
import Foundation
import Security

public enum GoogleSignInError: Swift.Error, Sendable, Equatable {
    case invalidClientID
    case randomGenerationFailed(OSStatus)
    case invalidCallback
    case cancelled
    case authorizationFailed(String)
    case invalidTokenResponse
    case tokenExchangeFailed(Int, String?)
}

public struct GoogleOAuthConfiguration: Sendable {
    public let clientID: String
    public let redirectScheme: String
    public let redirectURI: String

    public init(clientID: String) throws {
        let suffix = ".apps.googleusercontent.com"
        let allowed = CharacterSet(charactersIn:
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789.-+"
        )
        guard clientID.hasSuffix(suffix), clientID.count > suffix.count,
              clientID.split(separator: ".", omittingEmptySubsequences: false)
                  .allSatisfy({ !$0.isEmpty }),
              clientID.unicodeScalars.allSatisfy(allowed.contains)
        else { throw GoogleSignInError.invalidClientID }

        self.clientID = clientID
        redirectScheme = clientID.split(separator: ".").reversed().joined(separator: ".")
        redirectURI = "\(redirectScheme):/oauth2redirect"
    }
}

public struct GoogleAuthorizationRequest: Sendable {
    fileprivate let configuration: GoogleOAuthConfiguration
    fileprivate let verifier: String
    private let state: String
    public let authorizationURL: URL

    public init(configuration: GoogleOAuthConfiguration, requestsVerifiedEmail: Bool = false) throws {
        self.init(
            configuration: configuration, verifier: try Self.randomValue(), state: try Self.randomValue(),
            requestsVerifiedEmail: requestsVerifiedEmail
        )
    }

    init(
        configuration: GoogleOAuthConfiguration, verifier: String, state: String,
        requestsVerifiedEmail: Bool = false
    ) {
        self.configuration = configuration
        self.verifier = verifier
        self.state = state

        let challenge = Self.base64URL(Data(SHA256.hash(data: Data(verifier.utf8))))
        var components = URLComponents()
        components.scheme = "https"
        components.host = "accounts.google.com"
        components.path = "/o/oauth2/v2/auth"
        components.queryItems = [
            URLQueryItem(name: "client_id", value: configuration.clientID),
            URLQueryItem(name: "redirect_uri", value: configuration.redirectURI),
            URLQueryItem(name: "response_type", value: "code"),
            URLQueryItem(name: "scope", value: requestsVerifiedEmail ? "openid email" : "openid"),
            URLQueryItem(name: "code_challenge", value: challenge),
            URLQueryItem(name: "code_challenge_method", value: "S256"),
            URLQueryItem(name: "state", value: state),
            URLQueryItem(name: "prompt", value: "select_account"),
        ]
        authorizationURL = components.url!
    }

    public func authorizationCode(from callback: URL) throws -> String {
        guard callback.scheme?.lowercased() == configuration.redirectScheme.lowercased(),
              let items = URLComponents(url: callback, resolvingAgainstBaseURL: false)?.queryItems,
              items.filter({ $0.name == "state" }).map(\.value) == [state]
        else { throw GoogleSignInError.invalidCallback }

        if let error = items.first(where: { $0.name == "error" }) {
            if error.value == "access_denied" { throw GoogleSignInError.cancelled }
            guard let value = error.value, !value.isEmpty else { throw GoogleSignInError.invalidCallback }
            throw GoogleSignInError.authorizationFailed(value)
        }
        let codes = items.filter { $0.name == "code" }
        guard codes.count == 1, let code = codes.first?.value, !code.isEmpty else {
            throw GoogleSignInError.invalidCallback
        }
        return code
    }

    private static func randomValue() throws -> String {
        var bytes = [UInt8](repeating: 0, count: 32)
        let status = SecRandomCopyBytes(kSecRandomDefault, bytes.count, &bytes)
        guard status == errSecSuccess else { throw GoogleSignInError.randomGenerationFailed(status) }
        return base64URL(Data(bytes))
    }

    private static func base64URL(_ data: Data) -> String {
        data.base64EncodedString()
            .replacingOccurrences(of: "+", with: "-")
            .replacingOccurrences(of: "/", with: "_")
            .replacingOccurrences(of: "=", with: "")
    }
}

public struct GoogleTokenExchanger: Sendable {
    private let urlSession: URLSession

    public init(urlSession: URLSession = .shared) {
        self.urlSession = urlSession
    }

    public func exchange(code: String, for authorization: GoogleAuthorizationRequest) async throws -> String {
        var request = URLRequest(url: URL(string: "https://oauth2.googleapis.com/token")!)
        request.httpMethod = "POST"
        request.setValue("application/x-www-form-urlencoded", forHTTPHeaderField: "Content-Type")
        let fields = [
            ("client_id", authorization.configuration.clientID),
            ("code", code),
            ("code_verifier", authorization.verifier),
            ("grant_type", "authorization_code"),
            ("redirect_uri", authorization.configuration.redirectURI),
        ]
        request.httpBody = Data(fields.map { "\($0.0)=\(Self.formEncode($0.1))" }.joined(separator: "&").utf8)

        let (data, response) = try await urlSession.data(for: request)
        guard let http = response as? HTTPURLResponse else { throw GoogleSignInError.invalidTokenResponse }
        if !(200..<300).contains(http.statusCode) {
            let failure = try? JSONDecoder().decode(TokenFailure.self, from: data)
            throw GoogleSignInError.tokenExchangeFailed(http.statusCode, failure?.error)
        }
        guard let token = try? JSONDecoder().decode(TokenResponse.self, from: data),
              !token.idToken.isEmpty
        else { throw GoogleSignInError.invalidTokenResponse }
        return token.idToken
    }

    private static func formEncode(_ value: String) -> String {
        let unescaped = CharacterSet(charactersIn:
            "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789*-._"
        )
        return value.addingPercentEncoding(withAllowedCharacters: unescaped)!
            .replacingOccurrences(of: "%20", with: "+")
    }

    private struct TokenResponse: Decodable {
        let idToken: String

        enum CodingKeys: String, CodingKey { case idToken = "id_token" }
    }

    private struct TokenFailure: Decodable {
        let error: String
    }
}
