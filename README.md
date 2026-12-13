# iPhoneVR prototype (Linux x86-64)

iPhoneをSteamVRの仮想HMDとして登録し、iPhoneの姿勢をSteamVRへ送り、Linux PCの画面をiPhoneへ配信する試作プロジェクトです。PCとiPhoneを同じプライベートLANへ接続して使います。

## 構成

- `iPhoneVR.xcodeproj`: iOS 16以降。MJPEG映像表示、CoreMotion姿勢のHTTP送信、横向き表示。
- `PC/receiver.py`: Linuxデスクトップのキャプチャ配信と、姿勢データを受けるHTTPサーバー。
- `PC/driver`: Valve OpenVR Driver APIを使うLinux x86-64仮想HMDサーバードライバー。PCブリッジから姿勢を読み、SteamVRへ毎フレーム提出。

## Linux PCの準備

必要なものはSteamVR、Python 3.10以降、C++コンパイラ、CMake、Valve OpenVR SDKのヘッダーです。画面キャプチャはMSSとPillowを使います。LinuxデスクトップがX11の場合に動かしやすく、Wayland環境では画面取得が利用中のコンポジターやXWayland設定に依存します。

1. Valveの[OpenVR SDKリポジトリ](https://github.com/ValveSoftware/openvr)を取得します。`OPENVR_SDK_ROOT`には`headers/openvr_driver.h`を含むリポジトリのルートを指定します。
2. ドライバーをビルドします:

   ```sh
   cmake -S PC/driver -B PC/driver/build -DCMAKE_BUILD_TYPE=Release -DOPENVR_SDK_ROOT="$HOME/src/openvr"
   cmake --build PC/driver/build --config Release
   ```

   ライブラリは`PC/driver/bin/linux64/driver_iphonevr.so`に出力されます。

3. SteamVRの`vrpathreg`でドライバーディレクトリを登録します。通常はSteamライブラリ内のSteamVRにあります:

   ```sh
   find "$HOME/.steam" "$HOME/.local/share/Steam" -path '*/SteamVR/bin/linux64/vrpathreg' -print 2>/dev/null
   /path/to/SteamVR/bin/linux64/vrpathreg adddriver "$PWD/PC/driver"
   ```

   SteamVRを再起動するとiPhoneVRの仮想HMDが登録されます。削除する場合は同じ`vrpathreg`で`removedriver "$PWD/PC/driver"`を実行します。

4. PCブリッジを起動します:

   ```sh
   cd PC
   python3 -m venv .venv
   . .venv/bin/activate
   pip install -r requirements.txt
   python receiver.py
   ```

   使用ポートはTCP 8765です。ファイアウォールでプライベートLANからのアクセスを許可し、PCのLANアドレスを確認してください。キャプチャする画面は`IPHONEVR_MONITOR` (既定1)、配信速度は`IPHONEVR_FPS` (既定30)、最大幅は`IPHONEVR_MAX_WIDTH` (既定1920)で変更できます。

## iPhoneアプリ

MacのXcodeで`iPhoneVR.xcodeproj`を開き、実機を選択し、Signing & Capabilitiesで開発チームを設定してインストールします。アプリにローカルネットワークアクセスを許可し、接続欄に`http://PCのLANアドレス:8765`を入力して接続します。iPhoneをゴーグルに固定する前に、画面の向きと姿勢方向を確認してください。

## 通信と機能の範囲

- `GET /stream`: HTTP MJPEGのPC画面映像。
- `POST /pose`: `{ "qx", "qy", "qz", "qw", "timestamp" }`形式のCoreMotion姿勢。
- `GET /pose`: SteamVRドライバーが読む最新姿勢。
- OpenVRドライバーは姿勢を仮想HMDとしてSteamVRに提出するため、SteamVR対応ゲームの頭部向きを動かします。物理位置追跡はありません。

この試作の映像は選択したLinuxデスクトップ画面をキャプチャする方式です。SteamVRの左右眼画像を個別に受信する仕組みではなく、画面上に出したSteamVRミラー表示をiPhoneで見る運用を想定しています。iPhone上の中央線は左右を目視で分けるための目印に過ぎず、左右眼レンダリング、光学歪み補正、IPD調整、低遅延映像符号化、位置追跡、再接続制御は未実装です。MJPEGは帯域を多く使い、遅延も大きいため、長時間または安全に関わる用途向けではありません。

通信はHTTPで暗号化・認証されません。信頼できるプライベートLAN内でのみ使用してください。姿勢軸や前方の基準はCoreMotionとゲームの座標系の差により調整が必要な場合があります。
