# MP4 Downloader (서버용)

## 올리는 순서

1. [github.com](https://github.com)에 가입하고 새 저장소(New repository)를 **Private**으로 만듭니다.
2. **uploading an existing file**을 눌러 이 폴더 안의 파일을 모두 끌어다 놓고 **Commit changes**를 누릅니다.
   폴더째가 아니라 안에 든 파일들을 올려야 합니다.
3. [render.com](https://render.com)에 GitHub 계정으로 가입합니다.
4. **New > Web Service**에서 방금 만든 저장소를 고릅니다.
5. 설정은 이렇게 합니다.
   - Language: **Docker**
   - Region: **Singapore**
   - Instance Type: **Free**
   - Environment Variables: 이름 `SITE_PASSWORD`, 값은 내가 정한 비밀번호(8자 이상)
6. 배포 버튼을 누르고 몇 분 기다리면 `https://이름.onrender.com` 주소가 생깁니다.

휴대폰과 컴퓨터에서 그 주소를 열고 비밀번호를 한 번 입력하면 됩니다.

## 알아둘 점

- 무료 서버는 15분 동안 안 쓰면 잠들고, 다시 열 때 1분쯤 걸립니다.
- 무료 전송량은 한 달에 정해져 있습니다. 결제 수단을 등록해 두면 넘는 만큼 청구되고, 등록하지 않으면 그달 말까지 멈춥니다.
- 영상 하나는 최대 500MB이고, 파일은 서버에 약 15분만 보관됩니다.
- 유튜브와 인스타그램은 서버 접속을 막는 일이 많습니다. 그때는 컴퓨터용 버전을 쓰세요.
- 갑자기 안 되면 Render의 **Manual Deploy > Clear build cache & deploy**를 눌러 최신 버전으로 업데이트하세요.
- 비밀번호는 Render 설정에만 넣고, GitHub에 올리는 파일에는 적지 마세요.
