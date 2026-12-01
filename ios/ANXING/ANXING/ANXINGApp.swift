import ANXINGKit
import SwiftUI

@main
struct ANXINGApp: App {
    @Environment(\.scenePhase) private var scenePhase
    @State private var model = AppModel()
    @State private var confirmSignOut = false

    private struct BundleRefresh: Equatable {
        let eligible: Bool
        let account: UUID
        let client: ObjectIdentifier?
    }

    private struct NavigationObservation: Equatable {
        let map: ObjectIdentifier?
        let isActive: Bool
    }

    private struct CachedRoute: Equatable {
        let account: UUID
        let ready: Bool
        let route: UUID?
        let revision: Int64?
        let status: String?
    }

    private var inboxRefresh: BundleRefresh {
        BundleRefresh(
            eligible: scenePhase == .active && model.canUseOnlineFeatures && !model.isManagingSession,
            account: model.offline.identity,
            client: model.client.map { ObjectIdentifier($0) }
        )
    }

    private var banner: some View {
        Group {
            if model.canUseOnlineFeatures, let item = model.notifications.banner {
                HStack(spacing: Theme.Spacing.sm) {
                    Label(item.localizedTitle, systemImage: "bell.fill")
                        .font(.subheadline.weight(.semibold))
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .accessibilityElement(children: .combine)
                    Button { model.notifications.dismissBanner(item.id) } label: {
                        Image(systemName: "xmark")
                            .frame(minWidth: Theme.minTouchTarget, minHeight: Theme.minTouchTarget)
                    }
                    .accessibilityLabel(Text("關閉"))
                }
                .padding(.horizontal, Theme.Spacing.md)
                .background(.regularMaterial)
                .task(id: item.id) {
                    AccessibilityNotification.Announcement(item.localizedTitle).post()
                    do { try await Task.sleep(for: .seconds(6)) } catch { return }
                    model.notifications.dismissBanner(item.id)
                }
            }
        }
    }

    private var bundleRefresh: BundleRefresh {
        BundleRefresh(
            eligible: scenePhase == .active && model.isSignedIn && !model.isManagingSession
                && model.offline.isReady && model.offline.networkAvailable,
            account: model.offline.identity,
            client: model.client.map { ObjectIdentifier($0) }
        )
    }

    var body: some Scene {
        WindowGroup {
            let navigation = model.mapModel
            let navigationObservation = NavigationObservation(
                map: navigation.map { ObjectIdentifier($0) },
                isActive: scenePhase == .active && model.isSignedIn && navigation?.hasOpened == true
            )
            let route = navigation?.state.route
            let cachedRoute = CachedRoute(
                account: model.offline.identity,
                ready: model.offline.isReady && model.isSignedIn && !model.isManagingSession,
                route: route?.routeID, revision: route?.routingRevision, status: route?.status.rawValue
            )
            NavigationStack {
                Group {
                    if model.canUseOnlineFeatures || model.showsOfflineHome {
                        HomeView(model: model)
                    } else if model.authenticationState != nil {
                        LoginView(
                            canSignIn: model.canSignIn,
                            configurationMessage: model.loginConfigurationMessage
                                ?? (model.serverURL == nil ? String(localized: "尚未設定伺服器網址。") : nil),
                            isSigningIn: model.isManagingSession
                        ) {
                            Task { await model.signIn() }
                        }
                    } else {
                        ProgressView("正在讀取登入狀態")
                    }
                }
                .navigationTitle("安行")
                .toolbar {
                    #if DEBUG
                    ToolbarItem(placement: .topBarLeading) {
                        NavigationLink("開發設定") {
                            DevelopmentSettingsView(model: model)
                        }
                        .disabled(model.isManagingSession)
                    }
                    #endif
                    if model.isSignedIn || model.offline.hasLocalData {
                        ToolbarItem(placement: .topBarTrailing) {
                            Button("登出") { confirmSignOut = true }
                                .disabled(model.isManagingSession)
                        }
                    }
                }
                .safeAreaInset(edge: .bottom) {
                    if let failure = model.failure {
                        ErrorMessageView(failure: failure)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding(.horizontal, Theme.Spacing.lg)
                            .padding(.vertical, Theme.Spacing.md)
                            .background(.regularMaterial)
                            .overlay(alignment: .top) { Divider() }
                    }
                }
                .confirmationDialog("登出", isPresented: $confirmSignOut, titleVisibility: .visible) {
                    Button("登出", role: .destructive) { Task { await model.signOut() } }
                    Button("取消", role: .cancel) { }
                } message: {
                    Text("避難卡、最近路線和離線資料會從這支手機刪除")
                }
            }
            .safeAreaInset(edge: .bottom, spacing: 0) { banner }
            .tint(Theme.accent)
            .id(model.offline.identity)
            .task(id: model.client.map { ObjectIdentifier($0) }) {
                await model.observeAuthentication()
            }
            .task { await model.offline.observeNetwork() }
            .task(id: navigationObservation) {
                guard !Task.isCancelled, let navigation else { return }
                if navigationObservation.isActive {
                    await navigation.observe()
                } else {
                    await navigation.pause()
                }
            }
            .task(id: inboxRefresh) {
                let refresh = inboxRefresh
                guard !Task.isCancelled else { return }
                model.notifications.selectAccount(refresh.account)
                if refresh.eligible, let client = model.client {
                    await model.notifications.observe(using: client, identity: refresh.account)
                }
            }
            .task(id: cachedRoute) {
                if cachedRoute.ready, let route, model.offline.identity == cachedRoute.account {
                    await model.offline.saveLatestRoute(route)
                }
            }
            .task(id: bundleRefresh) {
                if bundleRefresh.eligible, let client = model.client {
                    await model.offline.refresh(using: client)
                }
            }
        }
    }
}
