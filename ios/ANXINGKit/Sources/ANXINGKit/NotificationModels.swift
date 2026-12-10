import Foundation

public struct NotificationData: Codable, Sendable {
    public enum Kind: String, Sendable {
        case crowdRatingRequested = "crowd_rating_requested"
        case routeChanged = "route_changed"
        case eventAnnouncement = "event_announcement"
        case earthquakeReport = "earthquake_report"
    }

    public let type: OpenAPIValue<Kind>
    public let notificationID: UUID
    public let eventID: UUID?
    public let checkInID: UUID?
    public let routeID: UUID?
    public let reason: OpenAPIValue<Route.RerouteReason>?
    public let routingRevision: String?
    public let announcementID: UUID?
    public let earthquakeID: UUID?

    enum CodingKeys: String, CodingKey {
        case type, reason
        case notificationID = "notification_id"
        case eventID = "event_id"
        case checkInID = "check_in_id"
        case routeID = "route_id"
        case routingRevision = "routing_revision"
        case announcementID = "announcement_id"
        case earthquakeID = "earthquake_id"
    }
}

public struct InboxNotification: Codable, Identifiable, Sendable {
    public struct Summary: Codable, Sendable {
        public let magnitude: Double?
        public let taipeiIntensity: String?
        public let announcementLine: String?
        public let shelterName: String?
        public let title: String?

        enum CodingKeys: String, CodingKey {
            case magnitude, title
            case taipeiIntensity = "taipei_intensity"
            case announcementLine = "announcement_line"
            case shelterName = "shelter_name"
        }
    }

    public let data: NotificationData
    public let summary: Summary?
    public let createdAt: Date
    @RequiredNullable public private(set) var readAt: Date?
    @RequiredNullable public private(set) var expiresAt: Date?
    public var id: UUID { data.notificationID }

    enum CodingKeys: String, CodingKey {
        case data, summary
        case createdAt = "created_at"
        case readAt = "read_at"
        case expiresAt = "expires_at"
    }
}

public struct NotificationPage: Codable, Sendable {
    public let items: [InboxNotification]
    @RequiredNullable public private(set) var nextCursor: String?

    enum CodingKeys: String, CodingKey {
        case items
        case nextCursor = "next_cursor"
    }
}

public struct NotificationRead: Encodable, Sendable {
    public let notificationIDs: [UUID]

    public init(notificationIDs: [UUID]) { self.notificationIDs = notificationIDs }

    enum CodingKeys: String, CodingKey { case notificationIDs = "notification_ids" }
}

public struct NotificationSettings: Codable, Sendable {
    @RequiredNullable public private(set) var email: String?
    public let emailVerified: Bool
    public let emailEarthquake: Bool
    public let emailRouteChanged: Bool

    enum CodingKeys: String, CodingKey {
        case email
        case emailVerified = "email_verified"
        case emailEarthquake = "email_earthquake"
        case emailRouteChanged = "email_route_changed"
    }
}

public struct NotificationSettingsInput: Codable, Sendable {
    public let emailEarthquake: Bool
    public let emailRouteChanged: Bool

    public init(emailEarthquake: Bool, emailRouteChanged: Bool) {
        self.emailEarthquake = emailEarthquake
        self.emailRouteChanged = emailRouteChanged
    }

    enum CodingKeys: String, CodingKey {
        case emailEarthquake = "email_earthquake"
        case emailRouteChanged = "email_route_changed"
    }
}
