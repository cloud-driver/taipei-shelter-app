import ANXINGKit
import SwiftUI

struct RoutePanel: View {
    let route: Route
    let state: RouteTracker.State
    let geometryUnavailable: Bool
    let canNavigate: Bool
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
        VStack(alignment: .leading, spacing: 8) {
            Text(route.shelterName).font(.headline).accessibilityAddTraits(.isHeader)
            if let rerouteBanner {
                VStack(alignment: .leading, spacing: 4) {
                    Label(rerouteBanner, systemImage: "arrow.triangle.turn.up.right.diamond")
                        .font(.subheadline.bold())
                    Text("依使用者回報，未經官方查證")
                        .font(.footnote)
                    TranslationDraftNotice()
                }
                .foregroundStyle(.primary)
                .padding(10)
                .frame(maxWidth: .infinity, alignment: .leading)
                .background(.orange.opacity(0.16), in: RoundedRectangle(cornerRadius: 8))
                .accessibilityElement(children: .combine)
            } else if let name = state.newShelterName {
                Label("已改到新場所：\(name)", systemImage: "arrow.triangle.turn.up.right.diamond")
            }
            Label(statusText, systemImage: statusIcon)
                .font(.subheadline.weight(.semibold))
            if case let .offline(_, lastUpdated) = state.connection {
                Label(
                    "離線：顯示 \(time(lastUpdated)) 取得的路線", systemImage: "wifi.slash"
                )
                .font(.subheadline)
            }
            if state.activity == .rerouting && rerouteBanner == nil {
                ProgressView("正在重新規劃")
            } else if state.activity == .idle && route.status != .known(.active) {
                Button("重新規劃", action: replan).disabled(!canNavigate)
            }

            if route.status.isPollable {
                LabeledContent("步行距離", value: distance(route.distanceM))
                LabeledContent("預估步行時間", value: walkingTime)
                LabeledContent("預計抵達", value: time(route.estimatedArrival))
                Text("路線有效至 \(time(route.validUntil))")
                    .foregroundStyle(.secondary)
                if geometryUnavailable {
                    Label("路線座標無法顯示", systemImage: "exclamationmark.triangle")
                }
                if route.steps.contains(where: \.hasStairs) {
                    Label("路線含樓梯", systemImage: "stairs")
                }
                ForEach(Array(route.warnings.enumerated()), id: \.offset) { _, warning in
                    Text(warning)
                }
                if route.status == .known(.active), !geometryUnavailable,
                   (state.error as? APIError)?.requiresNavigationReload != true,
                   !route.steps.isEmpty {
                    DisclosureGroup("路線步驟", isExpanded: $stepsExpanded) {
                        VStack(alignment: .leading, spacing: 8) {
                            ForEach(Array(route.steps.enumerated()), id: \.offset) { _, step in
                                let roadName = step.name.isEmpty ? String(localized: "未命名道路") : step.name
                                VStack(alignment: .leading, spacing: 2) {
                                    Text("\(maneuver(step.maneuver)) · \(roadName)")
                                    Text(distance(step.distanceM)).foregroundStyle(.secondary)
                                }
                                .accessibilityElement(children: .combine)
                            }
                        }
                        .frame(maxWidth: .infinity, alignment: .leading)
                        .padding(.vertical, 8)
                    }
                }
            }
        }
        .font(.subheadline)
        .onChange(of: route.routeID) { _, _ in stepsExpanded = false }
    }

    static func showsRoadNoRoute(route: Route?, error: any Error) -> Bool {
        guard let route, route.status == .known(.rerouteRequired),
              isRoadReason(route.rerouteReason) else { return false }
        return (error as? APIError)?.code == "NO_ROUTE"
    }

    private static func isRoadReason(_ reason: OpenAPIValue<Route.RerouteReason>?) -> Bool {
        reason == .known(.roadClosed) || reason == .known(.roadCongested)
    }

    private var rerouteBanner: String? {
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
           Self.isRoadReason(state.completedRerouteReason) || state.completedRerouteReason == .known(.shelterCrowded) {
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

    private func time(_ date: Date) -> String { Self.taipeiTime.string(from: date) }

    private func distance(_ metres: Double) -> String {
        if metres >= 1000 {
            let kilometres = (metres / 1000).formatted(.number.precision(.fractionLength(1)))
            return String(localized: "\(kilometres) km")
        }
        return String(localized: "\(metres.formatted(.number.precision(.fractionLength(0)))) m")
    }
}
