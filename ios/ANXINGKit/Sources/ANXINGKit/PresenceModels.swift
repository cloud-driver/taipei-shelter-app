import Foundation

public enum PresenceMethod: String, Codable, Sendable {
    case manual, gps
}

public struct CheckInInput: Codable, Sendable {
    public let routeID: UUID
    public let method: PresenceMethod
    public let fixes: [GPSFix]?

    public init(routeID: UUID, method: PresenceMethod, fixes: [GPSFix]? = nil) {
        self.routeID = routeID
        self.method = method
        self.fixes = fixes
    }

    enum CodingKeys: String, CodingKey {
        case routeID = "route_id"
        case method, fixes
    }

    public func encode(to encoder: any Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(routeID.uuidString.lowercased(), forKey: .routeID)
        try container.encode(method, forKey: .method)
        try container.encodeIfPresent(fixes, forKey: .fixes)
    }
}

public struct DepartureInput: Codable, Sendable {
    public let method: PresenceMethod
    public let fixes: [GPSFix]?

    public init(method: PresenceMethod, fixes: [GPSFix]? = nil) {
        self.method = method
        self.fixes = fixes
    }
}

public struct RatingInput: Codable, Sendable {
    public let level: Int

    public init(level: Int) {
        self.level = level
    }
}

public struct CheckIn: Codable, Identifiable, Sendable {
    public enum Status: String, Sendable { case present, departed }

    public enum DepartureMethod: String, Sendable {
        case manual, gps
        case eventEnded = "event_ended"
    }

    public let checkInID: UUID
    public let eventID: UUID
    public let routeID: UUID
    public let shelterID: String
    public let shelterName: String
    public let checkedInAt: Date
    public let arrivalMethod: OpenAPIValue<PresenceMethod>
    public let status: OpenAPIValue<Status>
    @RequiredNullable public private(set) var departedAt: Date?
    @RequiredNullable public private(set) var departureMethod: OpenAPIValue<DepartureMethod>?
    public let ratingDeadline: Date
    @RequiredNullable public private(set) var ratingLevel: Int?

    public var id: UUID { checkInID }

    enum CodingKeys: String, CodingKey {
        case checkInID = "check_in_id"
        case eventID = "event_id"
        case routeID = "route_id"
        case shelterID = "shelter_id"
        case shelterName = "shelter_name"
        case checkedInAt = "checked_in_at"
        case arrivalMethod = "arrival_method"
        case status
        case departedAt = "departed_at"
        case departureMethod = "departure_method"
        case ratingDeadline = "rating_deadline"
        case ratingLevel = "rating_level"
    }
}

public struct CurrentPresence: Codable, Sendable {
    @RequiredNullable public private(set) var checkIn: CheckIn?

    enum CodingKeys: String, CodingKey {
        case checkIn = "check_in"
    }
}

public struct ShelterOccupancy: Codable, Sendable {
    public let eventID: UUID
    public let shelterID: String
    public let activeAppUsers: Int
    public let ratingCounts: RatingCounts
    public let ratingWindowStartedAt: Date
    public let crowdStatus: OpenAPIValue<Shelter.CrowdStatus>
    public let navigationEnabled: Bool
    public let routingRevision: Int64
    public let asOf: Date

    enum CodingKeys: String, CodingKey {
        case eventID = "event_id"
        case shelterID = "shelter_id"
        case activeAppUsers = "active_app_users"
        case ratingCounts = "rating_counts"
        case ratingWindowStartedAt = "rating_window_started_at"
        case crowdStatus = "crowd_status"
        case navigationEnabled = "navigation_enabled"
        case routingRevision = "routing_revision"
        case asOf = "as_of"
    }
}

public enum CrowdOverrideAction: String, Codable, Sendable, CaseIterable {
    case auto
    case forcePause = "force_pause"
    case forceAllow = "force_allow"
}

public struct CrowdOverrideInput: Codable, Sendable {
    public let eventID: UUID
    public let action: CrowdOverrideAction
    @RequiredNullable public private(set) var expiresAt: Date?
    public let reason: String

    public init(eventID: UUID, action: CrowdOverrideAction, expiresAt: Date?, reason: String) {
        self.eventID = eventID
        self.action = action
        self.expiresAt = expiresAt
        self.reason = reason
    }

    enum CodingKeys: String, CodingKey {
        case eventID = "event_id"
        case action
        case expiresAt = "expires_at"
        case reason
    }

    public func encode(to encoder: any Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(eventID.uuidString.lowercased(), forKey: .eventID)
        try container.encode(action, forKey: .action)
        try container.encode(expiresAt, forKey: .expiresAt)
        try container.encode(reason, forKey: .reason)
    }
}

public struct CrowdOverride: Codable, Sendable {
    public let shelter: Shelter
    public let action: OpenAPIValue<CrowdOverrideAction>
    @RequiredNullable public private(set) var expiresAt: Date?
    public let routingRevision: Int64

    enum CodingKeys: String, CodingKey {
        case shelter, action
        case expiresAt = "expires_at"
        case routingRevision = "routing_revision"
    }
}

/// 手動報到後，須先取得一筆範圍內的定位才開始收集 GPS 離場樣本。
public struct PresenceDepartureGate: Sendable {
    private let checkedInAt: Date
    private var eligibleAfter: Date?

    public init(checkedInAt: Date, arrivalMethod: OpenAPIValue<PresenceMethod>) {
        self.checkedInAt = checkedInAt
        eligibleAfter = arrivalMethod == .known(.gps) ? checkedInAt : nil
    }

    public mutating func allows(
        _ fix: GPSFix, center: Coordinates, policy: Policy, now: Date
    ) -> Bool {
        if let eligibleAfter { return fix.observedAt > eligibleAfter }
        if fix.observedAt >= checkedInAt, isFreshPresenceFix(fix, policy: policy, now: now),
           let distance = presenceDistance(from: center, to: fix.location),
           distance <= Double(policy.departureRadiusM) {
            eligibleAfter = fix.observedAt
        }
        return false
    }
}

/// 只保留目前動作的第一筆有效定位，第二筆送出後就清除。
public struct PresenceGPSCollector: Sendable {
    public enum Direction: Sendable { case arrival, departure }

    private let policy: Policy
    private let center: Coordinates
    private let direction: Direction
    private var first: GPSFix?

    public init(policy: Policy, center: Coordinates, direction: Direction) {
        self.policy = policy
        self.center = center
        self.direction = direction
    }

    public mutating func record(_ fix: GPSFix, now: Date) -> [GPSFix]? {
        guard isFreshPresenceFix(fix, policy: policy, now: now), qualifies(fix) else {
            first = nil
            return nil
        }
        guard let previous = first, isFreshPresenceFix(previous, policy: policy, now: now) else {
            first = fix
            return nil
        }
        guard fix.observedAt.timeIntervalSince(previous.observedAt)
            >= Double(policy.gpsMinSampleGapSeconds)
        else { return nil }
        first = nil
        return [previous, fix]
    }

    private func qualifies(_ fix: GPSFix) -> Bool {
        guard let distance = presenceDistance(from: center, to: fix.location) else { return false }
        switch direction {
        case .arrival:
            return distance + fix.accuracyM <= Double(policy.arrivalRadiusM)
        case .departure:
            return distance - fix.accuracyM >= Double(policy.departureRadiusM)
        }
    }
}

private func isFreshPresenceFix(_ fix: GPSFix, policy: Policy, now: Date) -> Bool {
    let age = now.timeIntervalSince(fix.observedAt)
    return age >= -10 && age <= Double(policy.gpsMaxAgeSeconds)
        && fix.accuracyM > 0 && fix.accuracyM <= Double(policy.gpsMaxAccuracyM)
}

private func presenceDistance(from center: Coordinates, to point: Coordinates) -> Double? {
    guard (-90...90).contains(point.lat), (-180...180).contains(point.lon) else { return nil }
    let radians = Double.pi / 180
    let lat = center.lat * radians
    let pointLat = point.lat * radians
    let sinLat = sin((pointLat - lat) / 2)
    let sinLon = sin((point.lon - center.lon) * radians / 2)
    let haversine = sinLat * sinLat + cos(lat) * cos(pointLat) * sinLon * sinLon
    return 12_742_000 * asin(sqrt(min(1, max(0, haversine))))
}
