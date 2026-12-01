import Foundation

public struct OfflineBundle: Codable, Sendable {
    public struct Guidance: Codable, Sendable {
        public let duringShaking: String
        public let afterShaking: String
        public let refuge: String
        public let shelter: String

        enum CodingKeys: String, CodingKey {
            case duringShaking = "during_shaking"
            case afterShaking = "after_shaking"
            case refuge, shelter
        }
    }

    public struct Contact: Codable, Sendable {
        public let label: String
        public let number: String
    }

    public struct Destination: Codable, Sendable {
        public enum Kind: String, Sendable { case refuge, shelter }

        public let shelterID: String
        public let name: String
        public let district: String
        public let kind: OpenAPIValue<Kind>
        public let location: Coordinates
        @RequiredNullable public private(set) var address: String?
        @RequiredNullable public private(set) var capacity: Int?
        @RequiredNullable public private(set) var entrance: ShelterEntrance?

        enum CodingKeys: String, CodingKey {
            case shelterID = "shelter_id"
            case name, district, kind, location, address, capacity, entrance
        }
    }

    public let bundleVersion: String
    public let generatedAt: Date
    public let catalogVersion: String
    public let destinations: [Destination]
    public let guidance: Guidance
    public let contacts: [Contact]
    public let notices: [String]
    public let attribution: String

    enum CodingKeys: String, CodingKey {
        case bundleVersion = "bundle_version"
        case generatedAt = "generated_at"
        case catalogVersion = "catalog_version"
        case destinations, guidance, contacts, notices, attribution
    }
}

public enum OfflineBundleResult: Sendable {
    case notModified
    case updated(OfflineBundle, String?)
}

public struct EvacuationCardInput: Codable, Sendable {
    public let location: Coordinates

    public init(location: Coordinates) {
        self.location = location
    }
}

public struct EvacuationCard: Codable, Sendable {
    public struct Destination: Codable, Sendable {
        public let shelterID: String
        public let name: String
        public let district: String
        @RequiredNullable public private(set) var address: String?
        public let location: Coordinates
        @RequiredNullable public private(set) var capacity: Int?
        public let distanceM: Int
        public let minutes: Int
        public let minutesSlow: Int
        public let entranceVerified: Bool

        enum CodingKeys: String, CodingKey {
            case shelterID = "shelter_id"
            case name, district, address, location, capacity, minutes
            case distanceM = "distance_m"
            case minutesSlow = "minutes_slow"
            case entranceVerified = "entrance_verified"
        }
    }

    public let generatedAt: Date
    public let catalogVersion: String
    public let graphVersion: String
    public let originSnapM: Int
    public let speedMPS: Double
    public let slowSpeedMPS: Double
    public let refuge: [Destination]
    public let shelter: [Destination]

    enum CodingKeys: String, CodingKey {
        case generatedAt = "generated_at"
        case catalogVersion = "catalog_version"
        case graphVersion = "graph_version"
        case originSnapM = "origin_snap_m"
        case speedMPS = "speed_mps"
        case slowSpeedMPS = "slow_speed_mps"
        case refuge, shelter
    }
}
