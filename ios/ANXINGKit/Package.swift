// swift-tools-version: 6.0
import PackageDescription

let package = Package(
    name: "ANXINGKit",
    platforms: [.iOS(.v17), .macOS(.v14)],
    products: [.library(name: "ANXINGKit", targets: ["ANXINGKit"])],
    targets: [
        .target(name: "ANXINGKit"),
        .testTarget(
            name: "ANXINGKitTests",
            dependencies: ["ANXINGKit"],
            resources: [.copy("Fixtures")]
        ),
    ],
    swiftLanguageModes: [.v6]
)
