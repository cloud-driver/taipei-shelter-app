import SwiftUI

struct LoginView: View {
    let canSignIn: Bool
    let configurationMessage: String?
    let isSigningIn: Bool
    let signIn: () -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: 20) {
                TranslationDraftNotice()
                Text("第一次使用需要登入；只用 Google 帳號辨識身分，不會取得姓名或 Email。")

                Button(action: signIn) {
                    HStack {
                        if isSigningIn { ProgressView() }
                        Text("使用 Google 登入")
                    }
                    .frame(maxWidth: .infinity)
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.large)
                .disabled(!canSignIn || isSigningIn)

                if let configurationMessage {
                    Text(configurationMessage)
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            }
            .frame(maxWidth: 420, alignment: .leading)
            .padding()
        }
    }
}

#if DEBUG
#Preview("未設定登入") {
    NavigationStack {
        LoginView(
            canSignIn: false,
            configurationMessage: String(localized: "尚未設定 Google Client ID（見 ios/ANXING/README.md）"),
            isSigningIn: false,
            signIn: {}
        )
        .navigationTitle("安行")
    }
}
#endif
