# update-deals.yml 설치 안내 (1회, 30초)

`update-deals.yml` 은 TrueDeal Radar 수집 파이프라인을 하루 3회(09:10 · 15:10 · 21:10 KST) 자동 실행하는 GitHub Actions 워크플로입니다.

- Pickle(GitHub App) 연결에는 `workflows` 권한이 없어 이 저장소의 `.github/workflows/` 에 직접 커밋할 수 없습니다.
- 그래서 같은 파일을 이 폴더(`truedeal-workflow/update-deals.yml`)에 두었습니다. 저장소 주인 계정으로 GitHub 웹에서 **한 번만** 옮겨 주세요.

## 옮기는 방법 (GitHub 웹)

1. `https://github.com/Seoposi/Seoposi.github.io` → **Add file** → **Create new file**
2. 파일 이름 칸에 그대로 입력: `.github/workflows/update-deals.yml`
3. 이 폴더의 `update-deals.yml` 내용을 전부 복사해 붙여넣기 → **Commit changes**
4. 저장소 **Actions** 탭 → **Update TrueDeal deals** 워크플로가 보이면 완료 → **Run workflow**(dry_run 체크)로 1회 수동 실행해 확인

## 같이 해야 하는 것 (Secrets / Variables)

`Settings → Secrets and variables → Actions` 에서 키를 등록해야 실제 수집이 시작됩니다. 등록 전에는 파이프라인이 안전하게 빈 결과로 끝나고, 위젯에는 "아직 게재된 특가가 없습니다" 안내가 표시됩니다.

- Secrets: `DATA_GO_KR_API_KEY`, `NAVER_CLIENT_ID`, `NAVER_CLIENT_SECRET`, `COUPANG_ACCESS_KEY`, `COUPANG_SECRET_KEY`, `EBAY_APP_ID`, `EBAY_CLIENT_SECRET`, `ALIEXPRESS_APP_KEY`, `ALIEXPRESS_APP_SECRET` (해외 소스는 eBay/AliExpress/공식 RSS 중 하나만 있으면 됩니다)
- Variables: `TRUEDEAL_KEYWORDS`, `HISTORY_RETENTION_DAYS`, `TRUEDEAL_USD_KRW`, `GLOBAL_RSS_URLS`, `KCA_GOOD_IDS`

자세한 발급처는 저장소 루트 `README.md` 의 7번 체크리스트를 보세요.
