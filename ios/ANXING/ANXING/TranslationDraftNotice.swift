import SwiftUI

struct TranslationDraftNotice: View {
    var body: some View {
        if let language = Bundle.main.preferredLocalizations.first, language != "zh-Hant" {
            VStack(alignment: .leading, spacing: 2) {
                Text("翻譯草稿，尚未經母語者校對")
                Text(verbatim: "翻譯草稿，尚未經母語者校對")
            }
            .font(.footnote)
            .foregroundStyle(.secondary)
        }
    }
}
