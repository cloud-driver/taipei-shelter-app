import ANXINGKit
import SwiftUI

@main
struct ANXINGApp: App {
    @State private var model = AppModel()

    var body: some Scene {
        WindowGroup {
            NavigationStack {
                Group {
                    switch model.authenticationState {
                    case .signedIn:
                        if let client = model.client {
                            HomeView(client: client, reportFailure: { model.report($0, from: client) })
                                .id(ObjectIdentifier(client))
                        }
                    case .signedOut:
                        LoginView(
                            canSignIn: model.canSignIn,
                            configurationMessage: model.loginConfigurationMessage
                                ?? (model.serverURL == nil ? String(localized: "尚未設定伺服器網址。") : nil),
                            isSigningIn: model.isManagingSession
                        ) {
                            Task { await model.signIn() }
                        }
                    case nil:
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
                    if model.isSignedIn {
                        ToolbarItem(placement: .topBarTrailing) {
                            Button("登出") { Task { await model.signOut() } }
                                .disabled(model.isManagingSession)
                        }
                    }
                }
                .safeAreaInset(edge: .bottom) {
                    if let failure = model.failure {
                        ErrorMessageView(failure: failure)
                            .frame(maxWidth: .infinity, alignment: .leading)
                            .padding()
                            .background(.regularMaterial)
                    }
                }
                .task(id: model.client.map { ObjectIdentifier($0) }) {
                    await model.observeAuthentication()
                }
            }
        }
    }
}
