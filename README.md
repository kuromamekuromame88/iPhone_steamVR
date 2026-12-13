# iPhoneVR prototype (Linux x86-64)

iPhoneをSteamVRの仮想HMDとして登録し、iPhoneの姿勢をSteamVRへ送り、Linux PCの画面をiPhoneへ配信する試作プロジェクトです。PCとiPhoneを同じプライベートLANへ接続して使います。

## 構成

- `iPhoneVR.xcodeproj`: iOS 16以降。MJPEG映像表示、CoreMotion姿勢のHTTP送信、横向き表示。
- `PC/receiver.py`: Linuxデスクトップのキャプチャ配信と、姿勢データを受けるHTTPサーバー。
- `PC/driver`: Valve OpenVR Driver APIを使うLinux x86-64仮想HMDサーバードライバー。PCブリッジから姿勢を読み、SteamVRへ毎フレーム提出。

## Linux PCの準備

必要なものはSteamVR、Python 3.10以降、C++コンパイラ、CMake、Valve OpenVR SDKのヘッダーです。画面キャプチャはセッションに応じて自動で選びます。Waylandでは`grim`を使い、Hyprlandでは`hyprctl`からモニター名を取得します。X11（i3など）ではMSSを使います。Hyprlandでは`grim`が必要です（未導入なら`sudo apt install grim`）。Hyprland Wikiもスクリーンショットに`grim`を案内しています。[Hyprlandスクリーンショット案内](https://wiki.hypr.land/useful-utilities/screenshots-and-recording/)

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

   起動時にPCの既定経路からLAN側IPv4アドレスを選び、そのアドレスだけで待ち受けます（全インターフェースの`0.0.0.0`では待ち受けません）。起動ログに表示されたURLをiPhoneアプリに入力してください。複数のネットワークがあり別のアドレスを使う場合は、`IPHONEVR_HOST=192.168.1.20 python receiver.py`のようにPCのプライベートIPv4アドレスを指定できます（`ip -4 addr`で確認）。SteamVRドライバー向けの`127.0.0.1`接続も同時に維持します。プライベートアドレスが自動検出できない場合は、ログの案内に従って`IPHONEVR_HOST`を指定してください。使用ポートはTCP 8765です。ファイアウォールもプライベートLANからのアクセスに限定してください。キャプチャする画面は`IPHONEVR_MONITOR` (既定1)、配信速度は`IPHONEVR_FPS` (既定30)、最大幅は`IPHONEVR_MAX_WIDTH` (既定1920)で変更できます。

## iPhoneアプリ

MacのXcodeで`iPhoneVR.xcodeproj`を開き、実機を選択し、Signing & Capabilitiesで開発チームを設定してインストールします。アプリにローカルネットワークアクセスを許可し、接続欄に`http://PCのLANアドレス:8765`を入力して接続します。iPhoneをゴーグルに固定する前に、画面の向きと姿勢方向を確認してください。

## 通信と機能の範囲

- `GET /stream`: HTTP MJPEGのPC画面映像。
- `POST /pose`: `{ "qx", "qy", "qz", "qw", "timestamp" }`形式のCoreMotion姿勢。
- `GET /pose`: SteamVRドライバーが読む最新姿勢。
- OpenVRドライバーは姿勢を仮想HMDとしてSteamVRに提出するため、SteamVR対応ゲームの頭部向きを動かします。物理位置追跡はありません。

この試作の映像は選択したLinuxデスクトップ画面をキャプチャする方式です。SteamVRの左右眼画像を個別に受信する仕組みではなく、画面上に出したSteamVRミラー表示をiPhoneで見る運用を想定しています。iPhone上の中央線は左右を目視で分けるための目印に過ぎず、左右眼レンダリング、光学歪み補正、IPD調整、低遅延映像符号化、位置追跡、再接続制御は未実装です。MJPEGは帯域を多く使い、遅延も大きいため、長時間または安全に関わる用途向けではありません。

通信はHTTPで暗号化・認証されません。信頼できるプライベートLAN内でのみ使用してください。姿勢軸や前方の基準はCoreMotionとゲームの座標系の差により調整が必要な場合があります。

## 映像が黒い場合

サーバーを起動したターミナルに`Video capture: Wayland/grim`または`Video capture: X11/MSS`と出ることを確認してください。Hyprlandでは`grim`がスクリーンキャプチャに使われ、`IPHONEVR_MONITOR=1`は`hyprctl monitors -j`が返す最初の出力です。SteamVRミラーが別出力にある場合は、`hyprctl monitors`で順番を確認し、たとえば2番目なら`IPHONEVR_MONITOR=2 python receiver.py`で起動します。`grim`自体の取得確認には`grim -t png /tmp/iphonevr-capture.png`を実行し、作られた画像を開いてください。i3などのX11セッションでは次のコマンドで画素の明るさを確認できます（画像は保存しません）:

```sh
python - <<'PY'
from mss import MSS
with MSS() as capture:
    for index, monitor in enumerate(capture.monitors[1:], 1):
        image = capture.grab(monitor)
        pixels = image.rgb
        mean = sum(pixels) / len(pixels) if pixels else 0
        print(index, monitor, "平均輝度:", round(mean, 1), "最大値:", max(pixels, default=0))
PY
```

対象モニターで平均輝度と最大値がともに`0`なら、PC側のキャプチャが黒です。PCで取得した画像が正常なのにiPhoneが黒ければ、アプリを切断して再接続してください。
