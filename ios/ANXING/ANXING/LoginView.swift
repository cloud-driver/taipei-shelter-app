import SwiftUI

struct LoginView: View {
    @ScaledMetric(relativeTo: .largeTitle) private var logoSize = 56.0

    let canSignIn: Bool
    let configurationMessage: String?
    let isSigningIn: Bool
    let signIn: () -> Void

    var body: some View {
        ScrollView {
            VStack(alignment: .leading, spacing: Theme.Spacing.xl) {
                header
                TranslationDraftNotice()
                privacyCard
                signInButton
                if let configurationMessage {
                    ThemeBanner(tone: .notice, systemImage: "info.circle") {
                        Text(configurationMessage)
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                    }
                }
            }
            .frame(maxWidth: 440, alignment: .leading)
            .padding(Theme.Spacing.lg)
            .padding(.top, Theme.Spacing.md)
            .frame(maxWidth: .infinity)
        }
        .background(Color(uiColor: .systemGroupedBackground))
        .navigationBarTitleDisplayMode(.inline)
    }

    private var header: some View {
        let size = min(logoSize, 80)
        return HStack(alignment: .center, spacing: Theme.Spacing.md) {
            Image("AppLogo")
                .resizable()
                .frame(width: size, height: size)
                .clipShape(RoundedRectangle(cornerRadius: Theme.Radius.md, style: .continuous))
                .accessibilityLabel("安行")
                .accessibilityAddTraits(.isHeader)

            VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                Text("安行")
                    .font(.largeTitle.bold())
                    .accessibilityHidden(true)
                Text("臺北市震後步行避難")
                    .font(.subheadline)
                    .foregroundStyle(.secondary)
            }
        }
    }

    private var privacyCard: some View {
        HStack(alignment: .top, spacing: Theme.Spacing.md) {
            Image(systemName: "lock.shield")
                .font(.title3)
                .foregroundStyle(Theme.accent)
                .padding(.top, 2)
                .accessibilityHidden(true)
            Text("第一次使用需要使用 Google 登入。已驗證的 Email 只用於你開啟的通知。")
                .font(.subheadline)
                .foregroundStyle(.primary)
                .fixedSize(horizontal: false, vertical: true)
        }
        .themeCard(padding: Theme.Spacing.lg)
    }

    private var signInButton: some View {
        Button(action: signIn) {
            HStack(spacing: Theme.Spacing.sm) {
                if isSigningIn { ProgressView().tint(.white) }
                Text("使用 Google 登入")
                    .font(.headline)
            }
            .frame(maxWidth: .infinity, minHeight: Theme.minTouchTarget)
        }
        .buttonStyle(.borderedProminent)
        .controlSize(.large)
        .disabled(!canSignIn || isSigningIn)
    }
}

#if DEBUG
#Preview("可登入") {
    NavigationStack {
        LoginView(
            canSignIn: true,
            configurationMessage: nil,
            isSigningIn: false,
            signIn: {}
        )
        .navigationTitle("安行")
    }
    .tint(Theme.accent)
}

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
    .tint(Theme.accent)
}
#endif
