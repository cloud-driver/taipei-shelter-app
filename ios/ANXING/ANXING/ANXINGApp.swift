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
                    Text("避難卡和離線資料會從這支手機刪除")
                }
            }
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
            .task(id: bundleRefresh) {
                if bundleRefresh.eligible, let client = model.client {
                    await model.offline.refresh(using: client)
                }
            }
        }
    }
}
