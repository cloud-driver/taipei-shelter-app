import ANXINGKit
import Foundation
import SwiftUI

extension Shelter {
    var crowdLabel: String {
        switch crowdStatus {
        case .known(.reported): String(localized: "有回報")
        case .known(.paused): String(localized: "暫停推薦")
        case .known(.unknown), .unknown: String(localized: "未知")
        }
    }

    var crowdTone: Theme.Tone {
        switch crowdStatus {
        case .known(.reported): .notice
        case .known(.paused): .danger
        case .known(.unknown), .unknown: .unknown
        }
    }

    var crowdSymbol: String {
        switch crowdStatus {
        case .known(.reported): "person.2"
        case .known(.paused): "pause.circle"
        case .known(.unknown), .unknown: "questionmark.circle"
        }
    }

    var kindLabel: String {
        switch kind {
        case .known(.refuge): String(localized: "室外空曠處")
        case .known(.shelter): String(localized: "室內收容處所")
        case .unknown: String(localized: "類型未知")
        }
    }

    var kindTone: Theme.Tone {
        switch kind {
        case .known(.refuge): .openSpace
        case .known(.shelter): .shelter
        case .unknown: .unknown
        }
    }

    var kindSymbol: String {
        switch kind {
        case .known(.refuge): "tree"
        case .known(.shelter): "building.2"
        case .unknown: "mappin"
        }
    }

    var navigationLabel: String {
        if navigationEnabled { return String(localized: "可導航") }
        let reason: String = switch navigationDisabledReason {
        case .known(.closed): String(localized: "場所關閉")
        case .known(.unmapped): String(localized: "缺少可用座標")
        case .known(.unknownStatus): String(localized: "開設狀態未知")
        case .known(.crowdPaused): String(localized: "因擁擠暫停")
        case .known(.openingUnconfirmed): String(localized: "開設待確認")
        case .unknown, nil: String(localized: "原因未確認")
        }
        return String(localized: "不可導航：\(reason)")
    }

    var navigationTone: Theme.Tone {
        if navigationEnabled { return .accent }
        switch navigationDisabledReason {
        case .known(.closed), .known(.crowdPaused):
            return .danger
        case .known(.unmapped), .known(.unknownStatus), .known(.openingUnconfirmed), .unknown, nil:
            return .unknown
        }
    }

    var navigationSymbol: String {
        if navigationEnabled { return "figure.walk" }
        switch navigationDisabledReason {
        case .known(.crowdPaused): return "pause.circle"
        case .known(.closed): return "nosign"
        default: return "questionmark.circle"
        }
    }

    var isPausedOrClosed: Bool {
        crowdStatus == .known(.paused)
            || navigationDisabledReason == .known(.crowdPaused)
            || navigationDisabledReason == .known(.closed)
    }

    var entranceLabel: String {
        guard entrance?.verification == .known(.fieldVerified) else {
            return String(localized: "入口無障礙：未查核")
        }
        switch entranceStepFree {
        case .known(.yes): return String(localized: "入口階梯：已查核無階梯")
        case .known(.no): return String(localized: "入口階梯：已查核有階梯")
        case .known(.unknown), .unknown: return String(localized: "入口無障礙：未查核")
        }
    }

    var entranceTone: Theme.Tone {
        guard entrance?.verification == .known(.fieldVerified) else { return .unknown }
        switch entranceStepFree {
        case .known(.yes): return .accent
        case .known(.no): return .notice
        case .known(.unknown), .unknown: return .unknown
        }
    }
}
