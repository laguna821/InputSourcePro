# Input Source Pro Linux — Niri / Fcitx5

Input Source Pro의 입력 상태 조정·앱 감지·CJK 복구 구조를 Linux에 맞게 구현한 GPL 포트입니다. 원본 macOS 앱은 그대로 보존하며 Linux 코드는 이 디렉터리에 있습니다. 정확한 참고 버전과 대응 관계는 [UPSTREAM.json](UPSTREAM.json)에 기록했습니다.

## 동작

- 오른쪽 Alt(한/영)와 Ctrl+Space로 Fcitx5를 직접 전환합니다.
- 기본값은 앱을 바꿔도 마지막 한영 상태 유지입니다.
- 트레이의 한/A 아이콘이나 앱 메뉴의 **입력 전환 도우미**에서 앱별 기억·시작 언어를 설정합니다.
- Win+한/영은 임시 입력창을 거쳐 원래 창으로 돌아오는 입력 연결 복구입니다. 자동 복구 루프나 입력기 강제 재시작은 하지 않습니다.
- 포커스 변경은 Niri 이벤트로 수신합니다. 지연된 이전 요청은 세대 번호로 취소합니다. 입력 상태는 Fcitx5에서 다시 읽습니다.
- 창 제목, URL, 입력한 글, 클립보드는 수집하지 않습니다. 로컬 설정에는 앱 ID와 언어 상태만 저장합니다.

## 설치와 복원

현재 설치기는 이 노트북의 MacShell 프로필을 대상으로 합니다.

```sh
python3 linux/install.py
input-source-pro status --json
```

소스 변경 후에는 `python3 linux/install.py --update`로 앱만 갱신할 수 있습니다. 기존 설정과 최초 복원용 백업을 보존합니다.

설치 전 설정 원본은 `~/.local/state/input-source-pro-linux/backups/`에 보존합니다. 활성 Niri에 별도 include 하나를 추가하며 기존 Wine prefix·입력기·문서에는 손대지 않습니다.

```sh
python3 linux/install.py --rollback
```

자동 복원은 설치 후 사용자가 변경한 파일을 덮어쓰지 않습니다. 시스템 패키지 의존성은 Python, PyGObject, python-dbus, GTK3, libayatana-appindicator, Fcitx5와 Niri입니다.

## 검증

```sh
python3 -m unittest discover -s linux/tests -v
```

실제 앱 입력 검증은 별도 빈 입력창에 `gksrmf`를 키 이벤트로 입력하여 **한글** 조합을 확인합니다. Unicode 문자열을 직접 삽입하는 검사를 한글 IME 검증으로 취급하지 않습니다.

Niri 26.04의 Wayland 가상 키보드 경로는 실제 키보드와 동일한 IME/단축키 처리를 보장하지 않습니다. 검사 도구 `tests/fixed_keys.c`는 고정 US/한영 키맵을 쓰며, `tests/headless_matrix.py`는 전용 Xvfb 안의 Niri Winit 창에 XTest 이벤트를 전달하여 Niri의 일반 키보드 이벤트 경로를 검증합니다. 사용자 데스크톱, 입력기와 분리된 D-Bus/Fcitx5를 사용하고 테스트가 띄운 프로세스만 정상 종료합니다.

검증한 조합: GTK3/X11, GTK4/Wayland, Qt6/Wayland 기본 입력 경로, Electron43/Wayland(v3), Alacritty/Wayland, Wine11.23의 Notepad/XIM. 모두 한글·영문 조합/전환을 통과했습니다. 전역키가 실제 도우미에 도달하는 것, 앱별 기억, 빠른 포커스 전환 시 최신 의도 유지, 임시 입력창 복귀도 검사했습니다. Wine 검사는 별도 새 prefix의 빈 문서에서 수행하며 기존 카카오톡 prefix나 로그인 데이터는 사용하지 않습니다. 이는 장시간 사용 중 발생하는 모든 앱별 버그가 해결됐다는 보장은 아닙니다.

물리 입력 경로를 재현하는 격리 검사를 실행하려면:

```sh
sh linux/tests/build_keys.sh /tmp/isp-key-test
ISP_TEST_KEY_TOOL=/tmp/isp-key-test/fixed-keys python3 linux/tests/headless_matrix.py /tmp/isp-matrix /usr/bin/Xvfb
ISP_TEST_SUITE=wine ISP_TEST_KEY_TOOL=/tmp/isp-key-test/fixed-keys python3 linux/tests/headless_matrix.py /tmp/isp-wine /usr/bin/Xvfb
```

검사 도구에만 C 컴파일러, wayland-scanner, X11/XTest 개발 라이브러리, Xvfb와 해당 검사 앱이 필요합니다. 실제 도우미 실행에는 필요하지 않습니다.

macOS 전용 Carbon/AX·브라우저 URL 접근·기능키 전환 기능은 이 Linux 포트에 포함하지 않습니다. 현재 목적은 Niri에서 전역 한영 전환과 앱별 입력 상태를 관리하는 것입니다.
