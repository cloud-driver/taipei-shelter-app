import ANXINGKit
import Foundation
import Observation
import UIKit

@MainActor
@Observable
final class AppModel {
    private(set) var client: APIClient?
    private(set) var authenticationState: AuthenticationState?
    private(set) var serverURL: URL?
    private(set) var isManagingSession = false
    private(set) var failure: DisplayError?
    private(set) var mapModel: EvacuationMapModel?
    private(set) var noActiveEvent = false
    let loginConfigurationMessage: String?
    let offline = OfflineModel()
    let notifications = NotificationInboxModel()

    private let googleConfiguration: GoogleOAuthConfiguration?
    private let tokenStore = KeychainTokenStore(service: "io.github.clouddriver.anxing.session")
    private let device = DeviceIDProvider()
    private static let sessionServerURLKey = "anxing.session.serverURL"
    #if DEBUG
    private static let serverURLKey = "anxing.debug.serverURL"
    #endif

    init(bundle: Bundle = .main) {
        let clientID = bundle.object(forInfoDictionaryKey: "ANXINGGoogleClientID") as? String ?? ""
        if clientID.isEmpty {
            loginConfigurationMessage = String(
                localized: "尚未設定 Google Client ID（見 ios/ANXING/README.md）"
            )
            googleConfiguration = nil
        } else if let configuration = try? GoogleOAuthConfiguration(clientID: clientID),
                  let urlTypes = bundle.object(forInfoDictionaryKey: "CFBundleURLTypes") as? [[String: Any]],
                  urlTypes.contains(where: {
                      ($0["CFBundleURLSchemes"] as? [String])?.contains(configuration.redirectScheme) == true
                  }) {
            loginConfigurationMessage = nil
            googleConfiguration = configuration
        } else {
            loginConfigurationMessage = String(
                localized: "Google Client ID 或 URL scheme 設定有誤（見 ios/ANXING/README.md）"
            )
            googleConfiguration = nil
        }

        let configuredURL = bundle.object(forInfoDictionaryKey: "ANXINGAPIBaseURL") as? String
        #if DEBUG
        let savedURL = UserDefaults.standard.string(forKey: Self.serverURLKey)
        serverURL = savedURL.flatMap { try? ServerAddress.parse($0) }
            ?? configuredURL.flatMap { try? ServerAddress.parse($0) }
        #else
        serverURL = configuredURL.flatMap { try? ServerAddress.parse($0) }
        #endif
        guard let serverURL else {
            authenticationState = .signedOut
            return
        }
        do {
            let defaults = UserDefaults.standard
            if defaults.string(forKey: Self.sessionServerURLKey) != serverURL.absoluteString {
                try tokenStore.clear()
                defaults.set(serverURL.absoluteString, forKey: Self.sessionServerURLKey)
            }
            client = try APIClient(baseURL: serverURL, tokenStore: tokenStore)
        } catch {
            authenticationState = .signedOut
            failure = DisplayError(error)
        }
    }

    var canSignIn: Bool { client != nil && googleConfiguration != nil }

    var isSignedIn: Bool {
        signedInUserID != nil
    }

    var isAdmin: Bool {
        if case let .signedIn(user) = authenticationState { return user.role == .known(.admin) }
        return false
    }

    private var signedInUserID: UUID? {
        if case let .signedIn(user) = authenticationState { return user.userID }
        return nil
    }

    var showsOfflineHome: Bool {
        guard !offline.accountDisabled else { return false }
        if !isSignedIn { return offline.hasLocalData || offline.needsSignIn }
        return !offline.networkAvailable || offline.networkFailure || offline.needsSignIn
    }

    var canUseOnlineFeatures: Bool { isSignedIn && !showsOfflineHome && !offline.accountDisabled }

    func observeAuthentication() async {
        guard let client, let serverURL else { return }
        for await state in await client.authenticationStates() {
            guard !Task.isCancelled, self.client === client else { return }
            switch state {
            case let .signedIn(user):
                if isManagingSession { continue }
                if signedInUserID != user.userID { await clearNavigation() }
                await offline.activate(user: user, server: serverURL)
            case .signedOut:
                await clearNavigation()
                await offline.restore(server: serverURL)
            }
            guard !Task.isCancelled, self.client === client else { return }
            authenticationState = state
        }
    }

    func signIn() async {
        guard !isManagingSession, let client, let serverURL, let googleConfiguration else { return }
        isManagingSession = true
        failure = nil
        defer { isManagingSession = false }
        do {
            guard let window = UIApplication.shared.connectedScenes
                .compactMap({ $0 as? UIWindowScene })
                .first(where: { $0.activationState == .foregroundActive })?.keyWindow
            else { throw AppIssue.googlePresentationUnavailable }

            let authorization = try GoogleAuthorizationRequest(
                configuration: googleConfiguration, requestsVerifiedEmail: true
            )
            let callback = try await GoogleWebSignIn(anchor: window).authenticate(
                authorization, callbackScheme: googleConfiguration.redirectScheme
            )
            let code = try authorization.authorizationCode(from: callback)
            let idToken = try await GoogleTokenExchanger().exchange(code: code, for: authorization)
            let session = try await client.signIn(GoogleLogin(idToken: idToken, deviceID: device.deviceID()))
            if signedInUserID != session.user.userID { await clearNavigation() }
            await offline.activate(user: session.user, server: serverURL)
            offline.signedIn()
            authenticationState = .signedIn(session.user)
        } catch GoogleSignInError.cancelled {
            return
        } catch {
            report(error, from: client, isGoogleLogin: true)
        }
    }

    func signOut() async {
        guard !isManagingSession, let client else { return }
        isManagingSession = true
        failure = nil
        defer { isManagingSession = false }
        do {
            let canReachServer = offline.networkAvailable && !offline.networkFailure
            try await offline.wipe()
            authenticationState = .signedOut
            await clearNavigation()
            if canReachServer {
                try await client.signOut()
            } else {
                try await client.clearSession()
            }
        } catch {
            report(error, from: client)
        }
    }

    func report(_ error: (any Error)?, from source: APIClient, isGoogleLogin: Bool = false) {
        guard client === source else { return }
        guard let error else {
            failure = nil
            return
        }
        if error is CancellationError || (error as? URLError)?.code == .cancelled
            || (error as? APIClientError) == .authenticationChanged { return }
        if !isGoogleLogin { offline.noteAuthenticationError(error) }
        failure = DisplayError(error, isGoogleLogin: isGoogleLogin)
    }

    func setNavigationEvent(_ event: Event?, from source: APIClient) async {
        guard client === source, let userID = signedInUserID, !isManagingSession, !Task.isCancelled else { return }
        let previous = mapModel
        if let event, let previous, previous.event.eventID == event.eventID {
            await previous.updateEvent(event)
            return
        }

        let account = offline.identity
        // 停止舊地圖也可能取消發現事件變更的重新載入工作。
        await previous?.retire()
        guard mapModel === previous, client === source, signedInUserID == userID,
              offline.identity == account else { return }

        mapModel = event.map { event in
            EvacuationMapModel(client: source, event: event) { [weak self] previous, active in
                guard let self, self.mapModel === previous else { return }
                await self.setNavigationEvent(active, from: source)
            }
        }
        noActiveEvent = event == nil
        if noActiveEvent { report(nil, from: source) }
    }

    private func clearNavigation() async {
        let previous = mapModel
        mapModel = nil
        noActiveEvent = false
        await previous?.retire()
    }

    #if DEBUG
    func changeServer(to address: String) async throws -> URL {
        let newURL = try ServerAddress.parse(address)
        guard newURL != serverURL || client == nil else { return newURL }
        guard !isManagingSession else { throw AppIssue.sessionBusy }
        isManagingSession = true
        defer { isManagingSession = false }

        if let client {
            try await client.clearSession()
        } else {
            try tokenStore.clear()
        }
        let newClient = try APIClient(baseURL: newURL, tokenStore: tokenStore)
        offline.clearView()
        authenticationState = .signedOut
        client = newClient
        serverURL = newURL
        failure = nil
        UserDefaults.standard.set(newURL.absoluteString, forKey: Self.sessionServerURLKey)
        UserDefaults.standard.set(newURL.absoluteString, forKey: Self.serverURLKey)
        await clearNavigation()
        return newURL
    }

    func testConnection(to address: String) async throws -> Health {
        let url = try ServerAddress.parse(address)
        let probe = try APIClient(baseURL: url, tokenStore: InMemoryTokenStore())
        return try await probe.health()
    }
    #endif
}

private enum ServerAddress {
    static func parse(_ address: String) throws -> URL {
        let trimmed = address.trimmingCharacters(in: .whitespacesAndNewlines)
        guard var components = URLComponents(string: trimmed),
              let scheme = components.scheme?.lowercased(),
              let host = components.host?.lowercased(), !host.isEmpty,
              scheme == "https" || (scheme == "http" && ["127.0.0.1", "localhost"].contains(host)),
              components.user == nil, components.password == nil,
              components.query == nil, components.fragment == nil
        else { throw AppIssue.invalidServerURL }

        components.scheme = scheme
        var path = components.percentEncodedPath
        while path.last == "/" { path.removeLast() }
        if !path.hasSuffix("/api/v1") { path += "/api/v1" }
        components.percentEncodedPath = path
        guard let url = components.url else { throw AppIssue.invalidServerURL }
        return url
    }
}
