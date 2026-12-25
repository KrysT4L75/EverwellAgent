// swift-tools-version: 5.9
import PackageDescription

let package = Package(
    name: "EverwellComputerHelper",
    platforms: [.macOS(.v13)],
    products: [
        .library(name: "EverwellComputerCore", targets: ["EverwellComputerCore"]),
        .executable(name: "everwell-computer-helper", targets: ["EverwellComputerHelper"]),
    ],
    targets: [
        .target(name: "EverwellComputerCore"),
        .executableTarget(name: "EverwellComputerHelper", dependencies: ["EverwellComputerCore"]),
        .testTarget(name: "EverwellComputerCoreTests", dependencies: ["EverwellComputerCore"]),
    ]
)
