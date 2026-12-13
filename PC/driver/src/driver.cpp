#include <openvr_driver.h>

#include <arpa/inet.h>
#include <sys/socket.h>
#include <unistd.h>

#include <atomic>
#include <chrono>
#include <cmath>
#include <cstdio>
#include <cstring>
#include <functional>
#include <memory>
#include <string>
#include <thread>

namespace {
std::atomic<double> qx{0}, qy{0}, qz{0}, qw{1};
std::atomic<bool> havePose{false};
std::atomic<double> lastPoseTime{0};
constexpr char kSerial[] = "IPHONEVR001";

double ReadNumber(const std::string& text, const char* key, double fallback) {
    const std::string needle = std::string("\"") + key + "\":";
    auto pos = text.find(needle);
    if (pos == std::string::npos) return fallback;
    try { return std::stod(text.substr(pos + needle.size())); }
    catch (...) { return fallback; }
}

bool GetPoseJson(std::string& body) {
    const int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return false;
    timeval timeout{0, 250000};
    setsockopt(fd, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
    setsockopt(fd, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout));
    sockaddr_in address{};
    address.sin_family = AF_INET;
    address.sin_port = htons(8765);
    address.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (connect(fd, reinterpret_cast<sockaddr*>(&address), sizeof(address)) != 0) { close(fd); return false; }
    constexpr char request[] = "GET /pose HTTP/1.0\r\nHost: 127.0.0.1\r\nConnection: close\r\n\r\n";
    if (send(fd, request, sizeof(request) - 1, 0) < 0) { close(fd); return false; }
    char buffer[2048];
    std::string response;
    for (;;) {
        const auto count = recv(fd, buffer, sizeof(buffer), 0);
        if (count <= 0) break;
        response.append(buffer, count);
        if (response.size() > 8192) break;
    }
    close(fd);
    const auto split = response.find("\r\n\r\n");
    if (split == std::string::npos || response.find(" 200 ") == std::string::npos) return false;
    body = response.substr(split + 4);
    return true;
}

void PosePoller(std::atomic<bool>& running) {
    while (running.load()) {
        std::string body;
        if (GetPoseJson(body) && body.find("\"connected\":false") == std::string::npos) {
            double x = ReadNumber(body, "qx", 0), y = ReadNumber(body, "qy", 0);
            double z = ReadNumber(body, "qz", 0), w = ReadNumber(body, "qw", 1);
            const double norm = std::sqrt(x*x + y*y + z*z + w*w);
            if (norm > 0.5 && norm < 1.5) {
                qx = x / norm; qy = y / norm; qz = z / norm; qw = w / norm; havePose = true;
                lastPoseTime = std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count();
            }
        }
        const double now = std::chrono::duration<double>(std::chrono::system_clock::now().time_since_epoch()).count();
        if (now - lastPoseTime.load() > 1.0) havePose = false;
        std::this_thread::sleep_for(std::chrono::milliseconds(8));
    }
}

class Display final : public vr::IVRDisplayComponent {
public:
    bool IsDisplayOnDesktop() override { return true; }
    bool IsDisplayRealDisplay() override { return false; }
    void GetRecommendedRenderTargetSize(uint32_t* width, uint32_t* height) override { *width=2160; *height=1200; }
    void GetEyeOutputViewport(vr::EVREye eye, uint32_t* x, uint32_t* y, uint32_t* width, uint32_t* height) override {
        *x = eye == vr::Eye_Left ? 0 : 1080; *y=0; *width=1080; *height=1200;
    }
    void GetProjectionRaw(vr::EVREye, float* left, float* right, float* top, float* bottom) override {
        *left=-1; *right=1; *top=-1; *bottom=1;
    }
    vr::DistortionCoordinates_t ComputeDistortion(vr::EVREye, float u, float v) override {
        vr::DistortionCoordinates_t result{};
        for (int i=0; i<2; ++i) result.rfRed[i]=result.rfGreen[i]=result.rfBlue[i]=(i ? v : u);
        return result;
    }
    void GetWindowBounds(int32_t* x, int32_t* y, uint32_t* width, uint32_t* height) override {
        *x=0; *y=0; *width=2160; *height=1200;
    }
    bool ComputeInverseDistortion(vr::HmdVector2_t*, vr::EVREye, uint32_t, float, float) override { return false; }
};

class HMD final : public vr::ITrackedDeviceServerDriver {
    uint32_t index = vr::k_unTrackedDeviceIndexInvalid;
    std::atomic<bool> running{false};
    std::thread poller;
    Display display;
public:
    vr::EVRInitError Activate(uint32_t deviceIndex) override {
        index = deviceIndex;
        auto props = vr::VRProperties()->TrackedDeviceToPropertyContainer(index);
        vr::VRProperties()->SetStringProperty(props, vr::Prop_ModelNumber_String, "iPhoneVR");
        vr::VRProperties()->SetStringProperty(props, vr::Prop_ManufacturerName_String, "iPhoneVR");
        vr::VRProperties()->SetFloatProperty(props, vr::Prop_UserIpdMeters_Float, 0.064f);
        vr::VRProperties()->SetFloatProperty(props, vr::Prop_DisplayFrequency_Float, 60.f);
        vr::VRProperties()->SetBoolProperty(props, vr::Prop_IsOnDesktop_Bool, true);
        running = true;
        poller = std::thread(PosePoller, std::ref(running));
        return vr::VRInitError_None;
    }
    void Deactivate() override {
        running = false;
        if (poller.joinable()) poller.join();
        index = vr::k_unTrackedDeviceIndexInvalid;
    }
    void EnterStandby() override {}
    void* GetComponent(const char* name) override {
        return std::strcmp(name, vr::IVRDisplayComponent_Version) == 0 ? &display : nullptr;
    }
    void DebugRequest(const char*, char* response, uint32_t size) override { if (size) response[0]='\0'; }
    vr::DriverPose_t GetPose() {
        vr::DriverPose_t pose{};
        pose.qWorldFromDriverRotation.w=1; pose.qDriverFromHeadRotation.w=1;
        pose.qRotation={qw.load(), qx.load(), qy.load(), qz.load()};
        pose.vecPosition[1]=1.6;
        pose.poseIsValid=havePose.load();
        pose.deviceIsConnected=true;
        pose.result=pose.poseIsValid ? vr::TrackingResult_Running_OK : vr::TrackingResult_Uninitialized;
        pose.shouldApplyHeadModel=true;
        return pose;
    }
    void Update() {
        if (index != vr::k_unTrackedDeviceIndexInvalid)
            vr::VRServerDriverHost()->TrackedDevicePoseUpdated(index, GetPose(), sizeof(vr::DriverPose_t));
    }
};

class Provider final : public vr::IServerTrackedDeviceProvider {
    std::unique_ptr<HMD> hmd;
public:
    vr::EVRInitError Init(vr::IVRDriverContext* context) override {
        VR_INIT_SERVER_DRIVER_CONTEXT(context);
        hmd = std::make_unique<HMD>();
        return vr::VRServerDriverHost()->TrackedDeviceAdded(kSerial, vr::TrackedDeviceClass_HMD, hmd.get())
            ? vr::VRInitError_None : vr::VRInitError_Driver_Unknown;
    }
    const char* const* GetInterfaceVersions() override { return vr::k_InterfaceVersions; }
    void RunFrame() override { if (hmd) hmd->Update(); }
    bool ShouldBlockStandbyMode() override { return false; }
    void EnterStandby() override {}
    void LeaveStandby() override {}
    void Cleanup() override { hmd.reset(); }
};

Provider provider;
}

extern "C" __attribute__((visibility("default"))) void* HmdDriverFactory(const char* name, int* error) {
    if (std::strcmp(name, vr::IServerTrackedDeviceProvider_Version) == 0) {
        if (error) *error = vr::VRInitError_None;
        return &provider;
    }
    if (error) *error = vr::VRInitError_Init_InterfaceNotFound;
    return nullptr;
}
