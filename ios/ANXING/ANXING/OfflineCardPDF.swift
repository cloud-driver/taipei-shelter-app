import ANXINGKit
import UIKit

@MainActor
enum OfflineCardPDF {
    static func make(saved: SavedEvacuationCard, bundle: OfflineBundle?, locale: Locale) -> Data? {
        let text = NSMutableAttributedString(string: "")

        func append(_ value: String, font: UIFont = .systemFont(ofSize: 12), spacing: CGFloat = 4) {
            let style = NSMutableParagraphStyle()
            style.paragraphSpacing = spacing
            text.append(NSAttributedString(string: value + "\n", attributes: [
                .font: font, .foregroundColor: UIColor.black, .paragraphStyle: style,
            ]))
        }

        func heading(_ title: String) {
            append(title, font: .boldSystemFont(ofSize: 14), spacing: 6)
        }

        func destinations(_ title: String, _ places: [EvacuationCard.Destination]) {
            heading(title)
            if places.isEmpty { append(String(localized: "沒有可步行抵達的名冊場所。")) }
            for place in places {
                append(place.name, font: .boldSystemFont(ofSize: 12))
                append(place.cardDetails(locale: locale).joined(separator: "\u{2028}"), spacing: 8)
            }
        }

        if TranslationDraftNotice.isNeeded {
            append(String(localized: "翻譯草稿，尚未經母語者校對"))
            append("翻譯草稿，尚未經母語者校對", spacing: 8)
        }
        heading(String(localized: "地震避難卡"))
        append(saved.title, font: .boldSystemFont(ofSize: 18), spacing: 10)
        if let point = saved.meetingPoint {
            heading(String(localized: "家人集合點"))
            append(point, spacing: 8)
        }
        destinations(String(localized: "室外空曠處"), saved.card.refuge)
        destinations(String(localized: "收容處所"), saved.card.shelter)

        let guidance = OfflineGuidance(bundle: bundle)
        heading(String(localized: "地震避難指引"))
        for paragraph in guidance.paragraphs { append(paragraph) }
        heading(String(localized: "緊急電話"))
        for contact in guidance.contacts { append(contact.line) }
        heading(String(localized: "注意事項"))
        for notice in OfflineCardNotice.messages { append(notice) }
        append(guidance.attribution, spacing: 8)
        append(String(localized: "名冊版本 \(saved.card.catalogVersion)"))
        append(String(localized: "路網版本 \(saved.card.graphVersion)"))
        let date = offlineDate(saved.card.generatedAt, locale: locale)
        append(String(localized: "製作時間（臺北時間）\(date)"))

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
