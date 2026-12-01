import Foundation

/// 保留後端新增的列舉值，讓呼叫端仍可讀取同一份回應。
public enum OpenAPIValue<Known>: Codable, Sendable, Equatable
where Known: RawRepresentable & Sendable, Known.RawValue == String {
    case known(Known)
    case unknown(String)

    public init(rawValue: String) {
        if let value = Known(rawValue: rawValue) {
            self = .known(value)
        } else {
            self = .unknown(rawValue)
        }
    }

    public var rawValue: String {
        switch self {
        case .known(let value): value.rawValue
        case .unknown(let value): value
        }
    }

    public init(from decoder: any Decoder) throws {
        self.init(rawValue: try decoder.singleValueContainer().decode(String.self))
    }

    public func encode(to encoder: any Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(rawValue)
    }

    public static func == (lhs: Self, rhs: Self) -> Bool {
        lhs.rawValue == rhs.rawValue
    }
}

/// OpenAPI 中必須出現、值可為 null 的欄位。
@propertyWrapper
public struct RequiredNullable<Value: Codable & Sendable>: Codable, Sendable {
    public var wrappedValue: Value?

    public init(wrappedValue: Value?) {
        self.wrappedValue = wrappedValue
    }

    public init(from decoder: any Decoder) throws {
        wrappedValue = try decoder.singleValueContainer().decode(Value?.self)
    }

    public func encode(to encoder: any Encoder) throws {
        var container = encoder.singleValueContainer()
        try container.encode(wrappedValue)
    }
}

public enum ANXINGJSON {
    public static func decoder() -> JSONDecoder {
        let decoder = JSONDecoder()
        decoder.dateDecodingStrategy = .custom { decoder in
            let container = try decoder.singleValueContainer()
            let text = try container.decode(String.self)
            guard text.hasSuffix("Z"),
                  let date = try? Date.ISO8601FormatStyle(
                      includingFractionalSeconds: text.contains(".")
                  ).parse(text)
            else {
                throw DecodingError.dataCorruptedError(
                    in: container, debugDescription: "時間須符合 UTC ISO 8601 並以 Z 結尾"
                )
            }
            return date
        }
        return decoder
    }

    public static func encoder() -> JSONEncoder {
        let encoder = JSONEncoder()
        encoder.dateEncodingStrategy = .iso8601
        return encoder
    }
}

public enum JSONValue: Codable, Sendable, Equatable {
    case null
    case boolean(Bool)
    case integer(Int64)
    case number(Double)
    case string(String)
    case array([Self])
    case object([String: Self])

    public init(from decoder: any Decoder) throws {
        let container = try decoder.singleValueContainer()
        if container.decodeNil() { self = .null }
        else if let value = try? container.decode(Bool.self) { self = .boolean(value) }
        else if let value = try? container.decode(Int64.self) { self = .integer(value) }
        else if let value = try? container.decode(Double.self) { self = .number(value) }
        else if let value = try? container.decode(String.self) { self = .string(value) }
        else if let value = try? container.decode([Self].self) { self = .array(value) }
        else { self = .object(try container.decode([String: Self].self)) }
    }

    public func encode(to encoder: any Encoder) throws {
        var container = encoder.singleValueContainer()
        switch self {
        case .null: try container.encodeNil()
        case .boolean(let value): try container.encode(value)
        case .integer(let value): try container.encode(value)
        case .number(let value): try container.encode(value)
        case .string(let value): try container.encode(value)
        case .array(let value): try container.encode(value)
        case .object(let value): try container.encode(value)
        }
    }
}

/// OpenAPI 的 Error 回應內容。
public struct ErrorResponse: Codable, Sendable {
    public let code: String
    public let message: String
    public let requestID: UUID
    public let details: [String: JSONValue]?

    enum CodingKeys: String, CodingKey {
        case code, message, details
        case requestID = "request_id"
    }

    public init(from decoder: any Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        code = try container.decode(String.self, forKey: .code)
        message = try container.decode(String.self, forKey: .message)
        requestID = try container.decode(UUID.self, forKey: .requestID)
        details = container.contains(.details)
            ? try container.decode([String: JSONValue].self, forKey: .details) : nil
    }
}

public struct Health: Codable, Sendable {
    public enum Status: String, Sendable { case ready }

    public let status: OpenAPIValue<Status>
    public let apiVersion: String

    enum CodingKeys: String, CodingKey {
        case status
        case apiVersion = "api_version"
    }
}

public struct User: Codable, Sendable, Equatable {
    public enum Role: String, CaseIterable, Sendable { case member, admin }

    public let userID: UUID
    public let email: String?
    public let role: OpenAPIValue<Role>

    enum CodingKeys: String, CodingKey {
        case userID = "user_id"
        case role, email
    }
}

public struct GoogleLogin: Codable, Sendable {
    public let idToken: String
    public let deviceID: UUID

    public init(idToken: String, deviceID: UUID) {
        self.idToken = idToken
        self.deviceID = deviceID
    }

    enum CodingKeys: String, CodingKey {
        case idToken = "id_token"
        case deviceID = "device_id"
    }

    public func encode(to encoder: any Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(idToken, forKey: .idToken)
        try container.encode(deviceID.uuidString.lowercased(), forKey: .deviceID)
    }
}

public struct RefreshRequest: Codable, Sendable {
    public let refreshToken: String

    public init(refreshToken: String) {
        self.refreshToken = refreshToken
    }

    enum CodingKeys: String, CodingKey {
        case refreshToken = "refresh_token"
    }
}

public struct Session: Codable, Sendable {
    public enum TokenType: String, Sendable { case bearer = "Bearer" }

    public let tokenType: OpenAPIValue<TokenType>
    public let accessToken: String
    public let accessExpiresAt: Date
    public let refreshToken: String
    public let refreshExpiresAt: Date
    public let user: User

    enum CodingKeys: String, CodingKey {
        case tokenType = "token_type"
        case accessToken = "access_token"
        case accessExpiresAt = "access_expires_at"
        case refreshToken = "refresh_token"
        case refreshExpiresAt = "refresh_expires_at"
        case user
    }
}

public struct Event: Codable, Sendable {
    public enum Mode: String, Sendable { case drill, real }

    public let eventID: UUID
    public let mode: OpenAPIValue<Mode>
    public let title: String
    public let startsAt: Date
    @RequiredNullable public private(set) var endsAt: Date?
    public let graphVersion: String
    public let catalogVersion: String
    public let routingRevision: Int64
    public let policy: Policy
    @RequiredNullable public private(set) var earthquakeID: UUID?
    public let notice: String

    enum CodingKeys: String, CodingKey {
        case eventID = "event_id"
        case mode, title
        case startsAt = "starts_at"
        case endsAt = "ends_at"
        case graphVersion = "graph_version"
        case catalogVersion = "catalog_version"
        case routingRevision = "routing_revision"
        case policy
        case earthquakeID = "earthquake_id"
        case notice
    }
}

public struct Policy: Codable, Sendable {
    public let crowdLevel5Threshold: Int
    public let crowdWindowSeconds: Int
    public let ratingWindowSeconds: Int
    public let routeLifetimeSeconds: Int
    public let congestionTTLSeconds: Int
    public let congestionMultiplier: Double
    public let roadCongestionHighMultiplier: Double
    public let roadCongestionReporterThreshold: Int
    public let roadCongestionLevelThreshold: Int
    public let routePollSeconds: Int
    public let arrivalRadiusM: Int
    public let departureRadiusM: Int
    public let gpsMaxAccuracyM: Int
    public let gpsMaxAgeSeconds: Int
    public let gpsMinSampleGapSeconds: Int

    enum CodingKeys: String, CodingKey {
        case crowdLevel5Threshold = "crowd_level_5_threshold"
        case crowdWindowSeconds = "crowd_window_seconds"
        case ratingWindowSeconds = "rating_window_seconds"
        case routeLifetimeSeconds = "route_lifetime_seconds"
        case congestionTTLSeconds = "congestion_ttl_seconds"
        case congestionMultiplier = "congestion_multiplier"
        case roadCongestionHighMultiplier = "road_congestion_high_multiplier"
        case roadCongestionReporterThreshold = "road_congestion_reporter_threshold"
        case roadCongestionLevelThreshold = "road_congestion_level_threshold"
        case routePollSeconds = "route_poll_seconds"
        case arrivalRadiusM = "arrival_radius_m"
        case departureRadiusM = "departure_radius_m"
        case gpsMaxAccuracyM = "gps_max_accuracy_m"
        case gpsMaxAgeSeconds = "gps_max_age_seconds"
        case gpsMinSampleGapSeconds = "gps_min_sample_gap_seconds"
    }
}

public enum District: String, CaseIterable, Sendable {
    case beitou = "北投區"
    case shilin = "士林區"
    case neihu = "內湖區"
    case zhongshan = "中山區"
    case songshan = "松山區"
    case nangang = "南港區"
    case xinyi = "信義區"
    case daan = "大安區"
    case zhongzheng = "中正區"
    case wanhua = "萬華區"
    case datong = "大同區"
    case wenshan = "文山區"
}

public enum EntranceCondition: String, Sendable { case yes, no, unknown }

public struct ShelterEntrance: Codable, Sendable {
    public enum Verification: String, Sendable {
        case fieldVerified = "field_verified"
        case mapReference = "map_reference"
    }

    public let location: Coordinates
    public let stairs: OpenAPIValue<EntranceCondition>
    public let verification: OpenAPIValue<Verification>
    public let source: String
    @RequiredNullable public private(set) var verifiedAt: Date?

    enum CodingKeys: String, CodingKey {
        case location, stairs, verification, source
        case verifiedAt = "verified_at"
    }
}

public struct ShelterOpening: Codable, Sendable {
    public enum Status: String, Sendable { case open, closed }

    public let status: OpenAPIValue<Status>
    public let basisSource: String
    @RequiredNullable public private(set) var basisURL: URL?
    public let basisPublishedAt: Date
    public let setAt: Date
    public let version: Int

    enum CodingKeys: String, CodingKey {
        case status
        case basisSource = "basis_source"
        case basisURL = "basis_url"
        case basisPublishedAt = "basis_published_at"
        case setAt = "set_at"
        case version
    }
}

public struct Shelter: Codable, Sendable {
    public enum Kind: String, Sendable { case refuge, shelter }
    public enum OperationalStatus: String, Sendable { case open, closed, unknown }
    public enum CrowdStatus: String, Sendable { case unknown, reported, paused }
    public enum StatusSource: String, Sendable {
        case drill, catalog
        case officialNotice = "official_notice"
    }
    public enum NavigationDisabledReason: String, Sendable {
        case closed, unmapped
        case unknownStatus = "unknown_status"
        case crowdPaused = "crowd_paused"
        case openingUnconfirmed = "opening_unconfirmed"
    }

    public let shelterID: String
    public let name: String
    public let district: OpenAPIValue<District>
    @RequiredNullable public private(set) var location: Coordinates?
    public let operationalStatus: OpenAPIValue<OperationalStatus>
    public let statusSource: OpenAPIValue<StatusSource>
    public let crowdStatus: OpenAPIValue<CrowdStatus>
    public let navigationEnabled: Bool
    @RequiredNullable public private(set) var navigationDisabledReason:
        OpenAPIValue<NavigationDisabledReason>?
    public let entranceStepFree: OpenAPIValue<EntranceCondition>
    @RequiredNullable public private(set) var entrance: ShelterEntrance?
    public let statusUpdatedAt: Date
    public let kind: OpenAPIValue<Kind>
    @RequiredNullable public private(set) var opening: ShelterOpening?

    enum CodingKeys: String, CodingKey {
        case shelterID = "shelter_id"
        case name, district, location
        case operationalStatus = "operational_status"
        case statusSource = "status_source"
        case crowdStatus = "crowd_status"
        case navigationEnabled = "navigation_enabled"
        case navigationDisabledReason = "navigation_disabled_reason"
        case entranceStepFree = "entrance_step_free"
        case entrance
        case statusUpdatedAt = "status_updated_at"
        case kind, opening
    }
}

public struct ShelterPage: Codable, Sendable {
    public let items: [Shelter]
    @RequiredNullable public private(set) var nextCursor: String?
    public let routingRevision: Int64

    enum CodingKeys: String, CodingKey {
        case items
        case nextCursor = "next_cursor"
        case routingRevision = "routing_revision"
    }
}

public struct Coordinates: Codable, Sendable, Equatable {
    public let lat: Double
    public let lon: Double

    public init(lat: Double, lon: Double) {
        self.lat = lat
        self.lon = lon
    }
}

public struct LineString: Codable, Sendable {
    public enum GeometryType: String, Sendable { case lineString = "LineString" }

    public let type: OpenAPIValue<GeometryType>
    /// 每點依 GeoJSON 的 [longitude, latitude] 順序。
    public let coordinates: [[Double]]
}

public struct RouteInput: Codable, Sendable {
    public let eventID: UUID
    public let origin: Coordinates
    public let destinationShelterID: String?
    public let previousRouteID: UUID?

    public init(
        eventID: UUID, origin: Coordinates, destinationShelterID: String? = nil,
        previousRouteID: UUID? = nil
    ) {
        self.eventID = eventID
        self.origin = origin
        self.destinationShelterID = destinationShelterID
        self.previousRouteID = previousRouteID
    }

    enum CodingKeys: String, CodingKey {
        case eventID = "event_id"
        case origin
        case destinationShelterID = "destination_shelter_id"
        case previousRouteID = "previous_route_id"
    }

    public init(from decoder: any Decoder) throws {
        let container = try decoder.container(keyedBy: CodingKeys.self)
        eventID = try container.decode(UUID.self, forKey: .eventID)
        origin = try container.decode(Coordinates.self, forKey: .origin)
        destinationShelterID = container.contains(.destinationShelterID)
            ? try container.decode(String.self, forKey: .destinationShelterID) : nil
        previousRouteID = container.contains(.previousRouteID)
            ? try container.decode(UUID.self, forKey: .previousRouteID) : nil
    }

    public func encode(to encoder: any Encoder) throws {
        var container = encoder.container(keyedBy: CodingKeys.self)
        try container.encode(eventID.uuidString.lowercased(), forKey: .eventID)
        try container.encode(origin, forKey: .origin)
        try container.encodeIfPresent(destinationShelterID, forKey: .destinationShelterID)
        try container.encodeIfPresent(previousRouteID?.uuidString.lowercased(), forKey: .previousRouteID)
    }
}

public struct RouteStep: Codable, Sendable {
    public enum Maneuver: String, Sendable {
        case depart, `continue`
        case turnLeft = "turn_left"
        case turnRight = "turn_right"
        case uTurn = "u_turn"
    }

    public let name: String
    public let start: Coordinates
    public let maneuver: OpenAPIValue<Maneuver>
    public let distanceM: Double
    public let edgeIDs: [String]
    public let hasStairs: Bool

    enum CodingKeys: String, CodingKey {
        case name, start, maneuver
        case distanceM = "distance_m"
        case edgeIDs = "edge_ids"
        case hasStairs = "has_stairs"
    }
}

public struct Route: Codable, Sendable {
    public enum Status: String, Sendable {
        case active, superseded, completed, expired
        case rerouteRequired = "reroute_required"
    }
    public enum RerouteReason: String, Sendable {
        case roadClosed = "road_closed"
        case roadCongested = "road_congested"
        case shelterCrowded = "shelter_crowded"
        case shelterPaused = "shelter_paused"
        case shelterUnavailable = "shelter_unavailable"
    }

    public let routeID: UUID
    public let eventID: UUID
    public let shelterID: String
    public let shelterName: String
    public let graphVersion: String
    public let routingRevision: Int64
    public let status: OpenAPIValue<Status>
    @RequiredNullable public private(set) var rerouteReason: OpenAPIValue<RerouteReason>?
    @RequiredNullable public private(set) var checkInID: UUID?
    public let distanceM: Double
    public let durationSeconds: Int
    public let geometry: LineString
    public let steps: [RouteStep]
    public let warnings: [String]
    public let attribution: String
    public let createdAt: Date
    public let validUntil: Date

    enum CodingKeys: String, CodingKey {
        case routeID = "route_id"
        case eventID = "event_id"
        case shelterID = "shelter_id"
        case shelterName = "shelter_name"
        case graphVersion = "graph_version"
        case routingRevision = "routing_revision"
        case status
        case rerouteReason = "reroute_reason"
        case checkInID = "check_in_id"
        case distanceM = "distance_m"
        case durationSeconds = "duration_seconds"
        case geometry, steps, warnings, attribution
        case createdAt = "created_at"
        case validUntil = "valid_until"
    }
}
