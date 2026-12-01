import ANXINGKit
import SwiftUI

struct RoutePanel: View {
    let route: Route
    let state: RouteTracker.State
    let geometryUnavailable: Bool
    let canNavigate: Bool
    var readOnly = false
    let replan: () -> Void
    @State private var stepsExpanded = false

    private static let taipeiTime: DateFormatter = {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: "zh_TW")
        formatter.timeZone = TimeZone(identifier: "Asia/Taipei")
        formatter.dateFormat = "HH:mm"
        return formatter
    }()

    var body: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.md) {
            destinationHeader
            banners
            if !readOnly && state.activity == .rerouting && rerouteBanner == nil {
                ProgressView("正在重新規劃")
            } else if !readOnly && state.activity == .idle && route.status != .known(.active)
                        && route.status != .known(.completed) && route.checkInID == nil {
                Button("重新規劃", action: replan)
                    .buttonStyle(.bordered)
                    .frame(minHeight: Theme.minTouchTarget)
                    .disabled(!canNavigate)
            }
            if route.status.isPollable || readOnly {
                heroSummary
                warningsAndDisclaimers
                stepsDisclosure
            }
        }
        .font(.subheadline)
        .onChange(of: route.routeID) { _, _ in stepsExpanded = false }
    }

    private var destinationHeader: some View {
        ViewThatFits(in: .horizontal) {
            HStack(alignment: .center, spacing: Theme.Spacing.sm) {
                Text(route.shelterName)
                    .font(.title3.bold())
                    .accessibilityAddTraits(.isHeader)
                    .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: Theme.Spacing.sm)
                ThemeStatusChip(text: statusText, systemImage: statusIcon, tone: statusTone)
            }
            VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                Text(route.shelterName)
                    .font(.title3.bold())
                    .accessibilityAddTraits(.isHeader)
                    .fixedSize(horizontal: false, vertical: true)
                ThemeStatusChip(text: statusText, systemImage: statusIcon, tone: statusTone)
            }
        }
    }

    @ViewBuilder
    private var banners: some View {
        if let rerouteBanner {
            ThemeBanner(tone: .notice, systemImage: "arrow.triangle.turn.up.right.diamond") {
                Text(rerouteBanner)
                    .font(.subheadline.bold())
                    .foregroundStyle(.primary)
                if isUserReportedReroute {
                    Text("依使用者回報，未經官方查證")
                        .font(.footnote)
                        .foregroundStyle(.secondary)
                }
            }
            .accessibilityElement(children: .combine)
        } else if let name = state.newShelterName {
            ThemeBanner(tone: .accent, systemImage: "arrow.triangle.turn.up.right.diamond") {
                Text("已改到新場所：\(name)")
                    .font(.subheadline.weight(.semibold))
                    .foregroundStyle(.primary)
            }
        }
        if case let .offline(_, lastUpdated) = state.connection {
            ThemeBanner(tone: .notice, systemImage: "wifi.slash") {
                Text("離線：顯示 \(time(lastUpdated)) 取得的路線")
                    .font(.subheadline)
                    .foregroundStyle(.primary)
            }
        }
    }

    private var heroSummary: some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
            ViewThatFits(in: .horizontal) {
                HStack(alignment: .top, spacing: Theme.Spacing.md) {
                    metricColumn(
                        label: "預估步行時間",
                        value: walkingTime,
                        font: .title2.bold().monospacedDigit(),
                        valueColor: .primary
                    )
                    Divider()
                    metricColumn(
                        label: "步行距離",
                        value: distance(route.distanceM),
                        font: .title2.bold().monospacedDigit(),
                        valueColor: .primary
                    )
                    Divider()
                    metricColumn(
                        label: "預計抵達",
                        value: time(route.estimatedArrival),
                        font: .title3.weight(.semibold).monospacedDigit(),
                        valueColor: Theme.accent
                    )
                }
                VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                    LabeledContent("預估步行時間") {
                        Text(walkingTime).font(.title3.bold().monospacedDigit())
                    }
                    LabeledContent("步行距離") {
                        Text(distance(route.distanceM)).font(.title3.bold().monospacedDigit())
                    }
                    LabeledContent("預計抵達") {
                        Text(time(route.estimatedArrival))
                            .font(.headline.monospacedDigit())
                            .foregroundStyle(Theme.accent)
                    }
                }
            }
            Text("路線有效至 \(time(route.validUntil))")
                .font(.footnote)
                .foregroundStyle(.secondary)
        }
        .themeCard(tone: .accent, padding: Theme.Spacing.md)
    }

    private func metricColumn(
        label: LocalizedStringKey, value: String, font: Font, valueColor: Color
    ) -> some View {
        VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
            Text(label)
                .font(.caption)
                .foregroundStyle(.secondary)
                .lineLimit(1)
            Text(verbatim: value)
                .font(font)
                .foregroundStyle(valueColor)
                .lineLimit(1)
                .minimumScaleFactor(0.85)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .accessibilityElement(children: .combine)
    }

    @ViewBuilder
    private var warningsAndDisclaimers: some View {
        if geometryUnavailable {
            ThemeBanner(tone: .notice, systemImage: "exclamationmark.triangle") {
                Text("路線座標無法顯示")
                    .font(.subheadline)
            }
        }
        if route.steps.contains(where: \.hasStairs) {
            ThemeBanner(tone: .notice, systemImage: "stairs") {
                Text("路線含樓梯")
                    .font(.subheadline.weight(.medium))
            }
        }
        if !route.warnings.isEmpty {
            VStack(alignment: .leading, spacing: Theme.Spacing.xs) {
                ForEach(Array(route.warnings.enumerated()), id: \.offset) { _, warning in
                    HStack(alignment: .top, spacing: Theme.Spacing.xs) {
                        Image(systemName: "info.circle")
                            .font(.footnote)
                            .foregroundStyle(Theme.unknown)
                            .padding(.top, 2)
                            .accessibilityHidden(true)
                        Text(warning)
                            .font(.footnote)
                            .foregroundStyle(.secondary)
                            .fixedSize(horizontal: false, vertical: true)
                    }
                }
            }
        }
    }

    @ViewBuilder
    private var stepsDisclosure: some View {
        if route.status == .known(.active), !geometryUnavailable,
           (state.error as? APIError)?.requiresNavigationReload != true,
           !route.steps.isEmpty {
            DisclosureGroup("路線步驟", isExpanded: $stepsExpanded) {
                VStack(alignment: .leading, spacing: Theme.Spacing.sm) {
                    ForEach(Array(route.steps.enumerated()), id: \.offset) { index, step in
                        let roadName = step.name.isEmpty ? String(localized: "未命名道路") : step.name
                        if index > 0 { Divider() }
                        HStack(alignment: .top, spacing: Theme.Spacing.sm) {
                            Image(systemName: maneuverSymbol(step.maneuver))
                                .font(.subheadline.weight(.semibold))
                                .foregroundStyle(Theme.accent)
                                .frame(minWidth: 20)
                                .padding(.top, 2)
                                .accessibilityHidden(true)
                            VStack(alignment: .leading, spacing: 2) {
                                Text("\(maneuver(step.maneuver)) · \(roadName)")
                                    .foregroundStyle(.primary)
                                Text(distance(step.distanceM))
                                    .font(.footnote)
                                    .foregroundStyle(.secondary)
                            }
                        }
                        .accessibilityElement(children: .combine)
                    }
                }
                .frame(maxWidth: .infinity, alignment: .leading)
                .padding(.vertical, Theme.Spacing.sm)
            }
            .padding(.horizontal, Theme.Spacing.md)
            .padding(.vertical, Theme.Spacing.sm)
            .background(
                Theme.surface,
                in: RoundedRectangle(cornerRadius: Theme.Radius.sm, style: .continuous)
            )
            .overlay(
                RoundedRectangle(cornerRadius: Theme.Radius.sm, style: .continuous)
                    .strokeBorder(Theme.border.opacity(0.6), lineWidth: 1)
            )
        }
    }

    static func showsRoadNoRoute(route: Route?, error: any Error) -> Bool {
        guard let route, route.status == .known(.rerouteRequired),
              isRoadReason(route.rerouteReason) else { return false }
        return (error as? APIError)?.code == "NO_ROUTE"
    }

    private static func isRoadReason(_ reason: OpenAPIValue<Route.RerouteReason>?) -> Bool {
        reason == .known(.roadClosed) || reason == .known(.roadCongested)
    }

    private var isUserReportedReroute: Bool {
        let reason = route.status == .known(.rerouteRequired) ? route.rerouteReason : state.completedRerouteReason
        return Self.isRoadReason(reason) || reason == .known(.shelterCrowded)
    }

    private var rerouteBanner: String? {
        if route.status == .known(.rerouteRequired) {
            if route.rerouteReason == .known(.shelterPaused) {
                return String(localized: "管理員暫停推薦此場所")
            }
            if route.rerouteReason == .known(.shelterUnavailable) {
                return String(localized: "此場所目前無法導航")
            }
        }
        if route.status == .known(.rerouteRequired), route.rerouteReason == .known(.shelterCrowded) {
            return state.activity == .rerouting
                ? String(localized: "目的地擁擠，正在改到其他場所")
                : String(localized: "目的地擁擠，請重新規劃")
        }
        if route.status == .known(.rerouteRequired), Self.isRoadReason(route.rerouteReason) {
            if let error = state.error, Self.showsRoadNoRoute(route: route, error: error) {
                return String(localized: "找不到替代路線，請依現場狀況移動")
            }
            if state.activity != .idle {
                return route.rerouteReason == .known(.roadClosed)
                    ? String(localized: "前方道路已確認封閉，正在重新規劃路線")
                    : String(localized: "前方道路擁擠，正在重新規劃路線")
            }
            return route.rerouteReason == .known(.roadClosed)
                ? String(localized: "前方道路已確認封閉")
                : String(localized: "前方道路擁擠")
        }
        if route.status == .known(.active),
           state.completedRerouteReason != nil {
            if let name = state.newShelterName {
                return String(localized: "已改道，前往 \(name)")
            }
            return String(localized: "已改道")
        }
        return nil
    }

    private var statusText: String {
        switch route.status {
        case .known(.active): String(localized: "路線有效")
        case .known(.rerouteRequired): String(localized: "路線需更新：\(rerouteReason)")
        case .known(.superseded): String(localized: "此路線已由新路線取代")
        case .known(.completed): String(localized: "已完成")
        case .known(.expired): String(localized: "路線已到期")
        case .unknown: String(localized: "路線狀態未確認")
        }
    }

    private var statusTone: Theme.Tone {
        switch route.status {
        case .known(.active): .accent
        case .known(.completed): .success
        case .known(.rerouteRequired): .notice
        default: .unknown
        }
    }

    private var walkingTime: String {
        let minutes = (Double(route.durationSeconds) / 60).rounded(.up)
        let count = minutes.formatted(.number.precision(.fractionLength(0)))
        return String(localized: "\(count) 分鐘")
    }

    private var statusIcon: String {
        switch route.status {
        case .known(.active): "arrow.triangle.turn.up.right.diamond"
        case .known(.completed): "checkmark.circle"
        default: "exclamationmark.triangle"
        }
    }

    private var rerouteReason: String {
        switch route.rerouteReason {
        case .known(.roadClosed): String(localized: "道路封閉")
        case .known(.roadCongested): String(localized: "道路擁擠")
        case .known(.shelterCrowded): String(localized: "場所擁擠")
        case .known(.shelterPaused): String(localized: "管理員暫停推薦此場所")
        case .known(.shelterUnavailable): String(localized: "場所暫停")
        case .unknown, nil: String(localized: "原因未確認")
        }
    }

    private func maneuver(_ value: OpenAPIValue<RouteStep.Maneuver>) -> String {
        switch value {
        case .known(.depart): String(localized: "出發")
        case .known(.continue): String(localized: "直行")
        case .known(.turnLeft): String(localized: "左轉")
        case .known(.turnRight): String(localized: "右轉")
        case .known(.uTurn): String(localized: "迴轉")
        case .unknown: String(localized: "繼續前進")
        }
    }

    private func maneuverSymbol(_ value: OpenAPIValue<RouteStep.Maneuver>) -> String {
        switch value {
        case .known(.depart): "figure.walk"
        case .known(.continue): "arrow.up"
        case .known(.turnLeft): "arrow.turn.up.left"
        case .known(.turnRight): "arrow.turn.up.right"
        case .known(.uTurn): "arrow.uturn.down"
        case .unknown: "arrow.forward"
        }
    }

    private func time(_ date: Date) -> String { Self.taipeiTime.string(from: date) }

    private func distance(_ metres: Double) -> String {
        if metres >= 1000 {
            let kilometres = (metres / 1000).formatted(.number.precision(.fractionLength(1)))
            return String(localized: "\(kilometres) km")
        }
        return String(localized: "\(metres.formatted(.number.precision(.fractionLength(0)))) m")
    }
}
