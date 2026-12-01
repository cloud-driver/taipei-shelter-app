import SwiftUI

struct TranslationDraftNotice: View {
    static var isNeeded: Bool {
        guard let language = Bundle.main.preferredLocalizations.first else { return false }
        return language != "zh-Hant"
    }

    var body: some View {
        if Self.isNeeded {
            ThemeBanner(tone: .notice, systemImage: "globe") {
                Text("翻譯草稿，尚未經母語者校對")
                Text(verbatim: "翻譯草稿，尚未經母語者校對")
            }
            .font(.footnote)
            .foregroundStyle(.secondary)
            .accessibilityElement(children: .combine)
        }
    }
}
