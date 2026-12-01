import Foundation

public struct Earthquake: Codable, Identifiable, Sendable {
    public struct Area: Codable, Sendable {
        public let area: String
        @RequiredNullable public private(set) var county: String?
        @RequiredNullable public private(set) var intensity: String?
    }

    public let earthquakeID: UUID
    public let source: String
    public let sourceDataset: String
    @RequiredNullable public private(set) var sourceReportNo: String?
    @RequiredNullable public private(set) var sourceURL: URL?
    public let occurredAt: Date
    @RequiredNullable public private(set) var issuedAt: Date?
    public let syncedAt: Date
    public let version: Int
    public let epicenter: Coordinates
    @RequiredNullable public private(set) var locationText: String?
    public let magnitude: Double
    @RequiredNullable public private(set) var magnitudeType: String?
    public let depthKM: Double
    public let intensities: [Area]
    public var id: UUID { earthquakeID }

    enum CodingKeys: String, CodingKey {
        case earthquakeID = "earthquake_id"
        case source, version, epicenter, magnitude, intensities
        case sourceDataset = "source_dataset"
        case sourceReportNo = "source_report_no"
        case sourceURL = "source_url"
        case occurredAt = "occurred_at"
        case issuedAt = "issued_at"
        case syncedAt = "synced_at"
        case locationText = "location_text"
        case magnitudeType = "magnitude_type"
        case depthKM = "depth_km"
    }
}

public struct EarthquakePage: Codable, Sendable {
    public enum SyncStatus: String, Sendable { case fresh, stale }
    public let items: [Earthquake]
    @RequiredNullable public private(set) var nextCursor: String?
    public let lastCompleteSyncAt: Date
    public let syncStatus: OpenAPIValue<SyncStatus>

    enum CodingKeys: String, CodingKey {
        case items
        case nextCursor = "next_cursor"
        case lastCompleteSyncAt = "last_complete_sync_at"
        case syncStatus = "sync_status"
    }
}

public struct EventStartInput: Codable, Sendable {
    public let mode: OpenAPIValue<Event.Mode>
    public let title: String
    @RequiredNullable public private(set) var earthquakeID: UUID?
    @RequiredNullable public private(set) var startsAt: Date?
    @RequiredNullable public private(set) var endsAt: Date?
    public let districts: [String]?
    public let shelterIDs: [String]?
    public let reason: String

    public init(
        mode: Event.Mode, title: String, earthquakeID: UUID? = nil, startsAt: Date? = nil,
        endsAt: Date? = nil, districts: [District]? = nil, shelterIDs: [String]? = nil, reason: String
    ) {
        self.mode = .known(mode)
        self.title = title
        self.earthquakeID = earthquakeID
        self.startsAt = startsAt
        self.endsAt = endsAt
        self.districts = districts?.map(\.rawValue)
        self.shelterIDs = shelterIDs
        self.reason = reason
    }

    enum CodingKeys: String, CodingKey {
        case mode, title, reason, districts
        case earthquakeID = "earthquake_id"
        case startsAt = "starts_at"
        case endsAt = "ends_at"
        case shelterIDs = "shelter_ids"
    }
}

public struct EventEndInput: Codable, Sendable {
    public let reason: String
    public init(reason: String) { self.reason = reason }
}

public struct AnnouncementInput: Codable, Sendable {
    public let title: String
    public let body: String
    public init(title: String, body: String) {
        self.title = title
        self.body = body
    }
}

public struct EventAnnouncement: Codable, Identifiable, Sendable {
    public let announcementID: UUID
    public let eventID: UUID
    public let title: String
    public let body: String
    public let publishedAt: Date
    public var id: UUID { announcementID }

    enum CodingKeys: String, CodingKey {
        case title, body
        case announcementID = "announcement_id"
        case eventID = "event_id"
        case publishedAt = "published_at"
    }
}

public struct AnnouncementPage: Codable, Sendable {
    public let items: [EventAnnouncement]
    @RequiredNullable public private(set) var nextCursor: String?

    enum CodingKeys: String, CodingKey {
        case items
        case nextCursor = "next_cursor"
    }
}

public struct ShelterOpeningInput: Codable, Sendable {
    public enum Status: String, Codable, Sendable { case open, closed, unknown }
    public let eventID: UUID
    public let status: Status
    @RequiredNullable public private(set) var basisSource: String?
    @RequiredNullable public private(set) var basisURL: URL?
    @RequiredNullable public private(set) var basisPublishedAt: Date?
    @RequiredNullable public private(set) var expectedVersion: Int?
    public let reason: String

    public init(
        eventID: UUID, status: Status, basisSource: String?, basisURL: URL?,
        basisPublishedAt: Date?, expectedVersion: Int?, reason: String
    ) {
        self.eventID = eventID
        self.status = status
        self.basisSource = basisSource
        self.basisURL = basisURL
        self.basisPublishedAt = basisPublishedAt
        self.expectedVersion = expectedVersion
        self.reason = reason
    }

    enum CodingKeys: String, CodingKey {
        case status, reason
        case eventID = "event_id"
        case basisSource = "basis_source"
        case basisURL = "basis_url"
        case basisPublishedAt = "basis_published_at"
        case expectedVersion = "expected_version"
    }
}

public struct ShelterOpeningUpdate: Codable, Sendable {
    public let shelter: Shelter
    public let routingRevision: Int64

    enum CodingKeys: String, CodingKey {
        case shelter
        case routingRevision = "routing_revision"
    }
}

public struct AdminUser: Codable, Identifiable, Sendable {
    public enum Status: String, Codable, CaseIterable, Sendable { case active, disabled }
    public let userID: UUID
    public let role: OpenAPIValue<User.Role>
    public let status: OpenAPIValue<Status>
    public let version: Int
    public var id: UUID { userID }

    enum CodingKeys: String, CodingKey {
        case userID = "user_id"
        case role, status, version
    }
}

public struct AdminUserPage: Codable, Sendable {
    public let items: [AdminUser]
    @RequiredNullable public private(set) var nextCursor: String?

    enum CodingKeys: String, CodingKey {
        case items
        case nextCursor = "next_cursor"
    }
}

public struct AccountAccessInput: Codable, Sendable {
    public let role: OpenAPIValue<User.Role>
    public let status: AdminUser.Status
    public let expectedVersion: Int
    public let reason: String

    public init(role: User.Role, status: AdminUser.Status, expectedVersion: Int, reason: String) {
        self.role = .known(role)
        self.status = status
        self.expectedVersion = expectedVersion
        self.reason = reason
    }

    enum CodingKeys: String, CodingKey {
        case role, status, reason
        case expectedVersion = "expected_version"
    }
}
