import ANXINGKit
import Foundation

extension Shelter {
    var crowdLabel: String {
        switch crowdStatus {
        case .known(.reported): String(localized: "有回報")
        case .known(.paused): String(localized: "暫停推薦")
        case .known(.unknown), .unknown: String(localized: "未知")
        }
    }

    var kindLabel: String {
        switch kind {
        case .known(.refuge): String(localized: "室外空曠處")
        case .known(.shelter): String(localized: "室內收容處所")
        case .unknown: String(localized: "類型未知")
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
}
