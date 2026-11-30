import ANXINGKit

extension Shelter {
    var kindLabel: String {
        switch kind {
        case .known(.refuge): "室外空曠處"
        case .known(.shelter): "室內收容處所"
        case .unknown: "類型未知"
        }
    }

    var navigationLabel: String {
        if navigationEnabled { return "可導航" }
        let reason: String = switch navigationDisabledReason {
        case .known(.closed): "場所關閉"
        case .known(.unmapped): "缺少可用座標"
        case .known(.unknownStatus): "開設狀態未知"
        case .known(.crowdPaused): "因擁擠暫停"
        case .known(.openingUnconfirmed): "開設待確認"
        case .unknown, nil: "原因未確認"
        }
        return "不可導航：\(reason)"
    }

    var entranceLabel: String {
        guard entrance?.verification == .known(.fieldVerified) else {
            return "入口無障礙：未查核"
        }
        switch entranceStepFree {
        case .known(.yes): return "入口階梯：已查核無階梯"
        case .known(.no): return "入口階梯：已查核有階梯"
        case .known(.unknown), .unknown: return "入口無障礙：未查核"
        }
    }
}
