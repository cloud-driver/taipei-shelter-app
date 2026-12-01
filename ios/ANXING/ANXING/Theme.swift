import SwiftUI
import UIKit

/// 安行共用視覺語意：配色、間距、圓角與標準卡片／橫幅／狀態標籤樣式。
enum Theme {
    enum Spacing {
        static let xs: CGFloat = 4
        static let sm: CGFloat = 8
        static let md: CGFloat = 12
        static let lg: CGFloat = 16
        static let xl: CGFloat = 20
    }

    enum Radius {
        static let sm: CGFloat = 8
        static let md: CGFloat = 12
        static let lg: CGFloat = 16
    }

    static let minTouchTarget: CGFloat = 44

    // MARK: - 語意色彩（淺色／深色模式皆符合 WCAG AA 對比）

    /// 全 App 單一主色（冷靜公共服務藍）。
    static let accent = dynamicColor(light: (20, 90, 134), dark: (58, 144, 214))

    static let actionAccent = dynamicColor(light: (20, 90, 134), dark: (160, 209, 245))
    static let onActionAccent = dynamicColor(light: (255, 255, 255), dark: (0, 0, 0))

    /// 室外空曠處／防災公園。
    static let openSpace = dynamicColor(light: (30, 111, 80), dark: (76, 194, 146))

    /// 室內收容處所。
    static let shelter = dynamicColor(light: (15, 107, 122), dark: (82, 196, 212))

    /// 使用者回報、待確認提醒（琥珀色；非官方查證）。
    static let notice = dynamicColor(light: (148, 82, 0), dark: (242, 180, 65))

    /// 關閉、暫停推薦、不可導航、錯誤或緊急電話強調（紅色）。
    static let danger = dynamicColor(light: (185, 28, 28), dark: (248, 113, 113))

    /// 未知或未查核狀態（中性灰；不用綠色表達未查核）。
    static let unknown = dynamicColor(light: (87, 96, 106), dark: (156, 163, 175))

    /// 僅用於已確認狀態（例如已完成報到、管理員已確認）。
    static let success = dynamicColor(light: (22, 101, 52), dark: (74, 222, 128))

    // MARK: - 地圖線條與標記

    static let mapRoute = dynamicColor(light: (20, 90, 134), dark: (75, 163, 227))
    static let mapNoticeLine = dynamicColor(light: (194, 109, 0), dark: (245, 158, 11))
    static let mapCandidateLine = dynamicColor(light: (71, 85, 105), dark: (148, 163, 184))

    // MARK: - 表面與邊線

    static let surface = Color(uiColor: .secondarySystemGroupedBackground)
    static let subtleFill = Color(uiColor: .tertiarySystemFill)
    static let border = Color(uiColor: .separator)

    enum Tone {
        case accent
        case openSpace
        case shelter
        case notice
        case danger
        case unknown
        case success

        var foreground: Color {
            switch self {
            case .accent: Theme.accent
            case .openSpace: Theme.openSpace
            case .shelter: Theme.shelter
            case .notice: Theme.notice
            case .danger: Theme.danger
            case .unknown: Theme.unknown
            case .success: Theme.success
            }
        }

        var fill: Color {
            switch self {
            case .accent:
                Theme.dynamicColor(light: (20, 90, 134), lightAlpha: 0.10, dark: (58, 144, 214), darkAlpha: 0.20)
            case .openSpace:
                Theme.dynamicColor(light: (30, 111, 80), lightAlpha: 0.10, dark: (76, 194, 146), darkAlpha: 0.18)
            case .shelter:
                Theme.dynamicColor(light: (15, 107, 122), lightAlpha: 0.10, dark: (82, 196, 212), darkAlpha: 0.18)
            case .notice:
                Theme.dynamicColor(light: (180, 100, 0), lightAlpha: 0.13, dark: (242, 180, 65), darkAlpha: 0.20)
            case .danger:
                Theme.dynamicColor(light: (185, 28, 28), lightAlpha: 0.11, dark: (248, 113, 113), darkAlpha: 0.20)
            case .unknown:
                Theme.dynamicColor(light: (87, 96, 106), lightAlpha: 0.10, dark: (156, 163, 175), darkAlpha: 0.18)
            case .success:
                Theme.dynamicColor(light: (22, 101, 52), lightAlpha: 0.11, dark: (74, 222, 128), darkAlpha: 0.18)
            }
        }

        var border: Color {
            switch self {
            case .accent:
                Theme.dynamicColor(light: (20, 90, 134), lightAlpha: 0.26, dark: (58, 144, 214), darkAlpha: 0.40)
            case .openSpace:
                Theme.dynamicColor(light: (30, 111, 80), lightAlpha: 0.26, dark: (76, 194, 146), darkAlpha: 0.38)
            case .shelter:
                Theme.dynamicColor(light: (15, 107, 122), lightAlpha: 0.26, dark: (82, 196, 212), darkAlpha: 0.38)
            case .notice:
                Theme.dynamicColor(light: (180, 100, 0), lightAlpha: 0.32, dark: (242, 180, 65), darkAlpha: 0.42)
            case .danger:
                Theme.dynamicColor(light: (185, 28, 28), lightAlpha: 0.30, dark: (248, 113, 113), darkAlpha: 0.42)
            case .unknown:
                Theme.dynamicColor(light: (87, 96, 106), lightAlpha: 0.24, dark: (156, 163, 175), darkAlpha: 0.34)
            case .success:
                Theme.dynamicColor(light: (22, 101, 52), lightAlpha: 0.30, dark: (74, 222, 128), darkAlpha: 0.40)
            }
        }
    }

    /// 現場擁擠評分 1–5 語意色（不使用綠色，避免暗示「一定有空位」）。
    static func crowdLevelTone(_ level: Int) -> Tone {
        switch level {
        case ...2: .accent
        case 3: .unknown
        case 4: .notice
        default: .danger
        }
    }

    private static func dynamicColor(
        light: (CGFloat, CGFloat, CGFloat),
        lightAlpha: CGFloat = 1,
        dark: (CGFloat, CGFloat, CGFloat),
        darkAlpha: CGFloat = 1
    ) -> Color {
        Color(uiColor: UIColor { traits in
            if traits.userInterfaceStyle == .dark {
                return UIColor(red: dark.0 / 255, green: dark.1 / 255, blue: dark.2 / 255, alpha: darkAlpha)
            }
            return UIColor(red: light.0 / 255, green: light.1 / 255, blue: light.2 / 255, alpha: lightAlpha)
        })
    }
}

// MARK: - 共用卡片、橫幅、狀態標籤與區塊標題

struct ThemeCardModifier: ViewModifier {
    let tone: Theme.Tone?
    let padding: CGFloat

    func body(content: Content) -> some View {
        content
            .padding(padding)
            .frame(maxWidth: .infinity, alignment: .leading)
            .background(
                tone?.fill ?? Theme.surface,
                in: RoundedRectangle(cornerRadius: Theme.Radius.md, style: .continuous)
            )
            .overlay(
                RoundedRectangle(cornerRadius: Theme.Radius.md, style: .continuous)
                    .strokeBorder(tone?.border ?? Theme.border.opacity(0.6), lineWidth: 1)
            )
    }
}

extension View {
    func themeCard(tone: Theme.Tone? = nil, padding: CGFloat = Theme.Spacing.md) -> some View {
        modifier(ThemeCardModifier(tone: tone, padding: padding))
    }
}

struct ThemeBanner<Content: View>: View {
    let tone: Theme.Tone
    let systemImage: String
    @ViewBuilder let content: Content

    var body: some View {
        HStack(alignment: .top, spacing: Theme.Spacing.sm) {
            Image(systemName: systemImage)
                .font(.subheadline.weight(.semibold))
                .foregroundStyle(tone.foreground)
                .padding(.top, 2)
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                content
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .padding(Theme.Spacing.md)
        .frame(maxWidth: .infinity, alignment: .leading)
        .background(
            tone.fill,
            in: RoundedRectangle(cornerRadius: Theme.Radius.sm, style: .continuous)
        )
        .overlay(
            RoundedRectangle(cornerRadius: Theme.Radius.sm, style: .continuous)
                .strokeBorder(tone.border, lineWidth: 1)
        )
    }
}

struct ThemeStatusChip: View {
    let text: String
    let systemImage: String
    let tone: Theme.Tone

    var body: some View {
        HStack(spacing: Theme.Spacing.xs) {
            Image(systemName: systemImage)
                .font(.caption.weight(.semibold))
                .accessibilityHidden(true)
            Text(verbatim: text)
                .font(.caption.weight(.semibold))
                .fixedSize(horizontal: false, vertical: true)
        }
        .foregroundStyle(tone.foreground)
        .padding(.horizontal, Theme.Spacing.sm)
        .padding(.vertical, Theme.Spacing.xs)
        .background(
            tone.fill,
            in: RoundedRectangle(cornerRadius: Theme.Radius.sm, style: .continuous)
        )
        .overlay(
            RoundedRectangle(cornerRadius: Theme.Radius.sm, style: .continuous)
                .strokeBorder(tone.border, lineWidth: 0.75)
        )
    }
}

struct ThemeSectionHeader: View {
    let title: LocalizedStringKey
    let systemImage: String
    var tone: Theme.Tone = .accent

    var body: some View {
        Label {
            Text(title)
        } icon: {
            Image(systemName: systemImage)
                .foregroundStyle(tone.foreground)
                .accessibilityHidden(true)
        }
        .font(.subheadline.weight(.semibold))
        .textCase(nil)
    }
}
