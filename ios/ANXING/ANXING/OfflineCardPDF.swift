import ANXINGKit
import UIKit

@MainActor
enum OfflineCardPDF {
    static func make(saved: SavedEvacuationCard, bundle: OfflineBundle?, locale: Locale) -> Data? {
        let text = NSMutableAttributedString(string: "")

        func append(
            _ value: String,
            font: UIFont = .systemFont(ofSize: 12),
            spacing: CGFloat = 4,
            before: CGFloat = 0
        ) {
            let style = NSMutableParagraphStyle()
            style.paragraphSpacing = spacing
            style.paragraphSpacingBefore = before
            style.lineSpacing = 2
            text.append(NSAttributedString(string: value + "\n", attributes: [
                .font: font, .foregroundColor: UIColor.black, .paragraphStyle: style,
            ]))
        }

        func heading(_ title: String, before: CGFloat = 10) {
            append(title, font: .boldSystemFont(ofSize: 15), spacing: 6, before: before)
        }

        func destinations(_ title: String, _ places: [EvacuationCard.Destination]) {
            heading(title)
            if places.isEmpty { append(String(localized: "沒有可步行抵達的名冊場所。")) }
            for place in places {
                append(place.name, font: .boldSystemFont(ofSize: 14), spacing: 3, before: 4)
                append(place.cardDetails(locale: locale).joined(separator: "\u{2028}"), spacing: 8)
            }
        }

        if TranslationDraftNotice.isNeeded {
            append(String(localized: "翻譯草稿，尚未經母語者校對"), font: .systemFont(ofSize: 11))
            append("翻譯草稿，尚未經母語者校對", font: .systemFont(ofSize: 11), spacing: 8)
        }
        append(String(localized: "地震避難卡"), font: .boldSystemFont(ofSize: 13), spacing: 4)
        append(saved.title, font: .boldSystemFont(ofSize: 22), spacing: 12)
        if let point = saved.meetingPoint {
            heading(String(localized: "家人集合點"), before: 4)
            append(point, font: .boldSystemFont(ofSize: 14), spacing: 10)
        }
        destinations(String(localized: "室外空曠處"), saved.card.refuge)
        destinations(String(localized: "收容處所"), saved.card.shelter)

        let guidance = OfflineGuidance(bundle: bundle)
        heading(String(localized: "地震避難指引"))
        for paragraph in guidance.paragraphs { append(paragraph, spacing: 5) }
        heading(String(localized: "緊急電話"))
        for contact in guidance.contacts {
            append(contact.line, font: .boldSystemFont(ofSize: 15), spacing: 5)
        }
        heading(String(localized: "注意事項"))
        for notice in OfflineCardNotice.messages { append("• " + notice, font: .systemFont(ofSize: 11), spacing: 4) }
        append(guidance.attribution, font: .systemFont(ofSize: 10), spacing: 8, before: 8)
        append(String(localized: "名冊版本 \(saved.card.catalogVersion)"), font: .systemFont(ofSize: 10), spacing: 2)
        append(String(localized: "路網版本 \(saved.card.graphVersion)"), font: .systemFont(ofSize: 10), spacing: 2)
        let date = offlineDate(saved.card.generatedAt, locale: locale)
        append(String(localized: "製作時間（臺北時間）\(date)"), font: .systemFont(ofSize: 10), spacing: 2)

        let pages = A4PageRenderer()
        pages.addPrintFormatter(UISimpleTextPrintFormatter(attributedText: text), startingAtPageAt: 0)
        let count = pages.numberOfPages
        guard count > 0 else { return nil }
        pages.prepare(forDrawingPages: NSRange(location: 0, length: count))
        return UIGraphicsPDFRenderer(bounds: pages.paperRect).pdfData { context in
            for index in 0..<count {
                context.beginPage()
                pages.drawPage(at: index, in: pages.printableRect)
            }
        }
    }
}

private final class A4PageRenderer: UIPrintPageRenderer {
    override var paperRect: CGRect {
        CGRect(x: 0, y: 0, width: 210 * 72 / 25.4, height: 297 * 72 / 25.4)
    }

    override var printableRect: CGRect { paperRect.insetBy(dx: 36, dy: 36) }
}
