import SwiftUI
import CoreMotion
import UIKit

@MainActor
final class HeadsetLink: ObservableObject {
    @Published var status = "未接続"
    @Published var server = UserDefaults.standard.string(forKey: "server") ?? "http://192.168.1.10:8765"
    @Published var streamURL: URL?

    private let motion = CMMotionManager()
    private var timer: Timer?
    private let session = URLSession(configuration: .default)
    private var sendingPose = false

    func connect() {
        guard let base = URL(string: server), base.scheme == "http", base.host != nil else {
            status = "PCのURLを確認してください"
            return
        }
        UserDefaults.standard.set(server, forKey: "server")
        disconnect()
        streamURL = base.appendingPathComponent("stream")
        motion.deviceMotionUpdateInterval = 1.0 / 90.0
        guard motion.isDeviceMotionAvailable else { status = "この端末で姿勢センサーを利用できません"; return }
        motion.startDeviceMotionUpdates(using: .xArbitraryCorrectedZVertical)
        timer = Timer.scheduledTimer(withTimeInterval: 1.0 / 60.0, repeats: true) { [weak self] _ in
            Task { @MainActor in self?.sendPose() }
        }
        status = "接続中 — 映像と姿勢を送受信しています"
    }

    func disconnect() {
        timer?.invalidate()
        timer = nil
        motion.stopDeviceMotionUpdates()
        streamURL = nil
        status = "未接続"
    }

    private func sendPose() {
        guard !sendingPose, let base = URL(string: server), let attitude = motion.deviceMotion?.attitude else { return }
        let q = attitude.quaternion
        let payload: [String: Double] = ["qx": q.x, "qy": q.y, "qz": q.z, "qw": q.w, "timestamp": Date().timeIntervalSince1970]
        var request = URLRequest(url: base.appendingPathComponent("pose"))
        request.httpMethod = "POST"
        request.setValue("application/json", forHTTPHeaderField: "Content-Type")
        request.httpBody = try? JSONSerialization.data(withJSONObject: payload)
        sendingPose = true
        session.dataTask(with: request) { [weak self] _, response, error in
            Task { @MainActor in
                guard let self else { return }
                self.sendingPose = false
                if error != nil || (response as? HTTPURLResponse)?.statusCode != 204 {
                    self.status = "PCとの姿勢通信を確認してください"
                }
            }
        }.resume()
    }
}

struct ContentView: View {
    @StateObject private var link = HeadsetLink()
    @State private var showControls = true

    var body: some View {
        ZStack {
            Color.black.ignoresSafeArea()
            if let url = link.streamURL {
                MJPEGView(url: url).id(url).ignoresSafeArea()
                    .overlay(alignment: .center) { Rectangle().fill(.white.opacity(0.18)).frame(width: 1) }
                    .onTapGesture { showControls.toggle() }
            }
            if showControls {
                VStack(spacing: 12) {
                    Text("iPhoneVR").font(.title2.bold())
                    TextField("PCのURL (例 http://192.168.1.20:8765)", text: $link.server)
                        .textInputAutocapitalization(.never).keyboardType(.URL).autocorrectionDisabled()
                        .textFieldStyle(.roundedBorder).frame(maxWidth: 460)
                    HStack {
                        Button("接続") { link.connect() }.buttonStyle(.borderedProminent)
                        Button("切断") { link.disconnect() }.buttonStyle(.bordered)
                    }
                    Text(link.status).font(.caption).foregroundStyle(.white.opacity(0.85))
                    Text("画面をタップすると操作欄を隠します").font(.caption2)
                }
                .padding(24).background(.black.opacity(0.78), in: RoundedRectangle(cornerRadius: 18))
                .foregroundStyle(.white).padding()
            }
        }
        .statusBarHidden()
        .onDisappear { link.disconnect() }
    }
}

struct MJPEGView: UIViewRepresentable {
    let url: URL
    func makeUIView(context: Context) -> UIImageView {
        let view = UIImageView()
        view.contentMode = .scaleAspectFit
        view.backgroundColor = .black
        context.coordinator.start(url, imageView: view)
        return view
    }
    func updateUIView(_ uiView: UIImageView, context: Context) {}
    func makeCoordinator() -> Coordinator { Coordinator() }

    final class Coordinator: NSObject {
        private var task: URLSessionDataTask?
        private var session: URLSession?
        private var streamDelegate: StreamDelegate?
        func start(_ url: URL, imageView: UIImageView) {
            let delegate = StreamDelegate { [weak imageView] data in
                DispatchQueue.main.async { imageView?.image = UIImage(data: data) }
            }
            streamDelegate = delegate
            let session = URLSession(configuration: .default, delegate: delegate, delegateQueue: nil)
            self.session = session
            var request = URLRequest(url: url)
            request.timeoutInterval = 3600
            task = session.dataTask(with: request)
            task?.resume()
        }
        deinit { task?.cancel(); session?.invalidateAndCancel() }
    }
}

final class StreamDelegate: NSObject, URLSessionDataDelegate {
    private var buffer = Data()
    private let onFrame: (Data) -> Void
    init(onFrame: @escaping (Data) -> Void) { self.onFrame = onFrame }
    func urlSession(_ session: URLSession, dataTask: URLSessionDataTask, didReceive data: Data) {
        buffer.append(data)
        let startMarker = Data([0xff, 0xd8]), endMarker = Data([0xff, 0xd9])
        while let start = buffer.range(of: startMarker),
              let end = buffer.range(of: endMarker, options: [], in: start.lowerBound..<buffer.endIndex) {
            onFrame(Data(buffer[start.lowerBound..<end.upperBound]))
            buffer.removeSubrange(..<end.upperBound)
        }
        if buffer.count > 8_000_000 { buffer.removeAll(keepingCapacity: true) }
    }
}
