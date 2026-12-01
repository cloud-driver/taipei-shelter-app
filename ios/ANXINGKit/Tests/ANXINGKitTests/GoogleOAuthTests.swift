import Foundation
import Testing
@testable import ANXINGKit

// 測試專用的合成識別碼。
let fixtureGoogleClientID = "test-only.apps.googleusercontent.com"
let rfc7636Verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"

@Test func derivesGoogleRedirectAndRejectsInvalidClientID() throws {
    let configuration = try GoogleOAuthConfiguration(clientID: fixtureGoogleClientID)
    #expect(configuration.redirectScheme == "com.googleusercontent.apps.test-only")
    #expect(configuration.redirectURI == "com.googleusercontent.apps.test-only:/oauth2redirect")
    #expect(throws: GoogleSignInError.invalidClientID) {
        try GoogleOAuthConfiguration(clientID: "invalid.example.com")
    }
    #expect(throws: GoogleSignInError.invalidClientID) {
        try GoogleOAuthConfiguration(clientID: ".apps.googleusercontent.com")
    }
}

@Test func authorizationURLUsesRFC7636ChallengeAndOnlyOpenID() throws {
    let configuration = try GoogleOAuthConfiguration(clientID: fixtureGoogleClientID)
    let authorization = GoogleAuthorizationRequest(
        configuration: configuration, verifier: rfc7636Verifier, state: "fixture-state"
    )
    let url = authorization.authorizationURL
    #expect(url.scheme == "https")
    #expect(url.host == "accounts.google.com")
    #expect(url.path == "/o/oauth2/v2/auth")
    let items = try #require(URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems)
    let expected: [String: String] = [
        "client_id": configuration.clientID,
        "redirect_uri": configuration.redirectURI,
        "response_type": "code",
        "scope": "openid",
        "code_challenge": "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM",
        "code_challenge_method": "S256",
        "state": "fixture-state",
        "prompt": "select_account",
    ]
    #expect(items.count == expected.count)
    #expect(Set(items) == Set(expected.map { URLQueryItem(name: $0.key, value: $0.value) }))
}

@Test func generatesIndependentUnpaddedAuthorizationValues() throws {
    let configuration = try GoogleOAuthConfiguration(clientID: fixtureGoogleClientID)
    let first = try GoogleAuthorizationRequest(configuration: configuration)
    let second = try GoogleAuthorizationRequest(configuration: configuration)
    let firstItems = try #require(URLComponents(url: first.authorizationURL, resolvingAgainstBaseURL: false)?.queryItems)
    let secondItems = try #require(URLComponents(url: second.authorizationURL, resolvingAgainstBaseURL: false)?.queryItems)
    for name in ["state", "code_challenge"] {
        let firstValue = try #require(firstItems.first { $0.name == name }?.value)
        let secondValue = try #require(secondItems.first { $0.name == name }?.value)
        #expect(firstValue.wholeMatch(of: /[A-Za-z0-9_-]{43}/) != nil)
        #expect(secondValue.wholeMatch(of: /[A-Za-z0-9_-]{43}/) != nil)
        #expect(firstValue != secondValue)
    }
}

@Test func callbackRequiresMatchingSchemeStateAndCodeAndMapsGoogleErrors() throws {
    let configuration = try GoogleOAuthConfiguration(clientID: fixtureGoogleClientID)
    let authorization = GoogleAuthorizationRequest(
        configuration: configuration, verifier: rfc7636Verifier, state: "fixture-state"
    )
    let redirect = configuration.redirectURI
    let ok = try #require(URL(string: "\(redirect)?state=fixture-state&code=a%2B%2F%3D"))
    #expect(try authorization.authorizationCode(from: ok) == "a+/=")

    let failures: [(String, GoogleSignInError)] = [
        ("\(redirect)?state=other&code=code", .invalidCallback),
        ("\(redirect)?code=code", .invalidCallback),
        ("\(redirect)?state=fixture-state&state=other&code=code", .invalidCallback),
        ("\(redirect)?state=fixture-state&error=access_denied", .cancelled),
        ("\(redirect)?state=fixture-state&error=server_error", .authorizationFailed("server_error")),
        ("\(redirect)?state=fixture-state", .invalidCallback),
        ("other:/oauth2redirect?state=fixture-state&code=code", .invalidCallback),
    ]
    for (value, error) in failures {
        let callback = try #require(URL(string: value))
        #expect(throws: error) { try authorization.authorizationCode(from: callback) }
    }
}

@Test func requestsVerifiedEmailForTheAppLogin() throws {
    let configuration = try GoogleOAuthConfiguration(clientID: fixtureGoogleClientID)
    let request = try GoogleAuthorizationRequest(configuration: configuration, requestsVerifiedEmail: true)
    let scopes = URLComponents(url: request.authorizationURL, resolvingAgainstBaseURL: false)?
        .queryItems?.first(where: { $0.name == "scope" })?.value
    #expect(scopes == "openid email")
}
