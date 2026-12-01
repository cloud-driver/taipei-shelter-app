import Foundation

public enum RoadReportKind: String, Codable, Sendable, CaseIterable {
    case closure, congestion
}

public enum RoadReportStatus: String, Codable, Sendable, CaseIterable {
    case pending, confirmed, rejected, resolved, expired
}

public struct RoadSegment: Codable, Sendable {
    public let edgeID: String
    public let name: String
    public let distanceM: Double
    public let matchedLocation: Coordinates
    public let geometry: LineString

    enum CodingKeys: String, CodingKey {
        case edgeID = "edge_id"
        case name
        case distanceM = "distance_m"
        case matchedLocation = "matched_location"
        case geometry
    }
}

public struct RoadSegments: Codable, Sendable {
    public let graphVersion: String
    public let items: [RoadSegment]

    enum CodingKeys: String, CodingKey {
        case graphVersion = "graph_version"
        case items
    }
}

public struct RoadSegmentDetail: Codable, Sendable {
    public let graphVersion: String
    public let edgeID: String
    public let name: String
    public let lengthM: Double
    public let geometry: LineString

    enum CodingKeys: String, CodingKey {
        case graphVersion = "graph_version"
        case edgeID = "edge_id"
        case name
        case lengthM = "length_m"
        case geometry
    }
}

public struct GPSFix: Codable, Sendable {
    public let location: Coordinates
    public let accuracyM: Double
    public let observedAt: Date

    public init(location: Coordinates, accuracyM: Double, observedAt: Date) {
        self.location = location
        self.accuracyM = accuracyM
        self.observedAt = observedAt
    }

    enum CodingKeys: String, CodingKey {
        case location
        case accuracyM = "accuracy_m"
        case observedAt = "observed_at"
    }
}

public struct RoadReportInput: Codable, Sendable {
    public let eventID: UUID
    public let graphVersion: String
    public let edgeID: String
    public let kind: RoadReportKind
    public let congestionLevel: Int?
    public let gpsFix: GPSFix?
    public let observedAt: Date
    public let note: String?

    public init(
        eventID: UUID, graphVersion: String, edgeID: String, kind: RoadReportKind,
        congestionLevel: Int? = nil, gpsFix: GPSFix? = nil, observedAt: Date, note: String? = nil
    ) {
        self.eventID = eventID
        self.graphVersion = graphVersion
        self.edgeID = edgeID
        self.kind = kind
        self.congestionLevel = kind == .congestion ? congestionLevel : nil
        self.gpsFix = gpsFix
        self.observedAt = observedAt
        self.note = note
    }

    enum CodingKeys: String, CodingKey {
        case eventID = "event_id"
        case graphVersion = "graph_version"
        case edgeID = "edge_id"
        case kind
        case congestionLevel = "congestion_level"
        case gpsFix = "gps_fix"
        case observedAt = "observed_at"
        case note
    }

    public func encode(to encoder: any Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(eventID.uuidString.lowercased(), forKey: .eventID)
        try container.encode(graphVersion, forKey: .graphVersion)
        try container.encode(edgeID, forKey: .edgeID)
        try container.encode(kind, forKey: .kind)
        if kind == .congestion {
            guard let congestionLevel, (1...5).contains(congestionLevel) else {
                throw EncodingError.invalidValue(
                    congestionLevel as Any,
                    .init(codingPath: container.codingPath + [CodingKeys.congestionLevel],
                          debugDescription: "擁擠回報須填寫 1 至 5 級")
                )
            }
            try container.encode(congestionLevel, forKey: .congestionLevel)
        }
        try container.encodeIfPresent(gpsFix, forKey: .gpsFix)
        try container.encode(observedAt, forKey: .observedAt)
        try container.encodeIfPresent(note, forKey: .note)
    }
}

public struct RoadReport: Codable, Identifiable, Sendable {
    public let reportID: UUID
    public let eventID: UUID
    public let graphVersion: String
    public let edgeID: String
    public let kind: OpenAPIValue<RoadReportKind>
    @RequiredNullable public private(set) var congestionLevel: Int?
    public let status: OpenAPIValue<RoadReportStatus>
    public let observedAt: Date
    public let createdAt: Date
    public let version: Int
    @RequiredNullable public private(set) var expiresAt: Date?

    public var id: UUID { reportID }

    enum CodingKeys: String, CodingKey {
        case reportID = "report_id"
        case eventID = "event_id"
        case graphVersion = "graph_version"
        case edgeID = "edge_id"
        case kind
        case congestionLevel = "congestion_level"
        case status
        case observedAt = "observed_at"
        case createdAt = "created_at"
        case version
        case expiresAt = "expires_at"
    }
}

public struct AdminRoadReport: Codable, Identifiable, Sendable {
    public let report: RoadReport
    public let note: String?
    public let reviewReason: String?

    public var id: UUID { report.id }

    private enum CodingKeys: String, CodingKey {
        case note
        case reviewReason = "review_reason"
    }

    public init(from decoder: any Decoder) throws {
        report = try RoadReport(from: decoder)
        let container = try decoder.container(keyedBy: CodingKeys.self)
        note = try container.decode(String?.self, forKey: .note)
        reviewReason = try container.decode(String?.self, forKey: .reviewReason)
    }

    public func encode(to encoder: any Encoder) throws {
        try report.encode(to: encoder)
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(note, forKey: .note)
        try container.encode(reviewReason, forKey: .reviewReason)
    }
}

public struct AdminRoadReportPage: Codable, Sendable {
    public let items: [AdminRoadReport]
    @RequiredNullable public private(set) var nextCursor: String?

    enum CodingKeys: String, CodingKey {
        case items
        case nextCursor = "next_cursor"
    }
}

public struct RatingCounts: Codable, Sendable {
    public let level1: Int
    public let level2: Int
    public let level3: Int
    public let level4: Int
    public let level5: Int

    enum CodingKeys: String, CodingKey {
        case level1 = "level_1"
        case level2 = "level_2"
        case level3 = "level_3"
        case level4 = "level_4"
        case level5 = "level_5"
    }
}

public struct RoadTraffic: Codable, Sendable {
    public enum Status: String, Sendable { case clear, closed, congested }

    public let eventID: UUID
    public let graphVersion: String
    public let edgeID: String
    public let status: OpenAPIValue<Status>
    public let confirmedClosureCount: Int
    public let congestionCounts: RatingCounts
    @RequiredNullable public private(set) var effectiveCongestionLevel: Int?
    @RequiredNullable public private(set) var weightMultiplier: Double?
    public let routingRevision: Int64
    public let asOf: Date

    enum CodingKeys: String, CodingKey {
        case eventID = "event_id"
        case graphVersion = "graph_version"
        case edgeID = "edge_id"
        case status
        case confirmedClosureCount = "confirmed_closure_count"
        case congestionCounts = "congestion_counts"
        case effectiveCongestionLevel = "effective_congestion_level"
        case weightMultiplier = "weight_multiplier"
        case routingRevision = "routing_revision"
        case asOf = "as_of"
    }
}

public struct RoadReviewInput: Codable, Sendable {
    public enum Action: String, Codable, Sendable { case confirmed, rejected, resolved }

    public let status: Action
    public let expectedVersion: Int
    public let reason: String

    public init(status: Action, expectedVersion: Int, reason: String) {
        self.status = status
        self.expectedVersion = expectedVersion
        self.reason = reason
    }

    enum CodingKeys: String, CodingKey {
        case status
        case expectedVersion = "expected_version"
        case reason
    }
}
