# Agent Toast 메이트 갤러리 / Mate Gallery

[Agent Toast](https://github.com/hopoduck/agent-toast)의 데스크톱 메이트 캐릭터를 공유하는 곳입니다. 앱의 메이트 탭에서 "갤러리"를 누르면 여기 올라온 캐릭터를 받을 수 있습니다.

A place to share desktop mate characters for [Agent Toast](https://github.com/hopoduck/agent-toast). The "Gallery" button on the app's mate tab downloads the characters listed here.

## 캐릭터 올리기 / Submitting

1. 앱의 메이트 탭에서 내 캐릭터 카드에 마우스를 올리고 공유 버튼을 누릅니다. 다운로드 폴더에 zip 파일이 생기고, 이어서 뜨는 알림의 "제출 양식 열기"로 양식을 엽니다.
2. 양식에 이름, 작가, 라이선스를 적고 zip 파일을 끌어다 놓아 제출합니다.
3. 잠시 뒤 봇이 무드별 그림을 모은 미리보기와 자동 검사 결과를 댓글로 답니다. 문제가 있으면 이슈를 수정해 zip을 다시 올리면 같은 댓글이 새로 고쳐집니다.
4. 메인테이너가 승인하면 바로 갤러리에 등록되고 이슈가 닫힙니다. 이슈 번호가 캐릭터 id가 됩니다.

1. On the app's mate tab, hover over your character's card and press the share button. A zip appears in your Downloads folder; open the form from "Open the form" on the notification that follows.
2. Fill in the name, author and license, drag the zip in, and submit.
3. Shortly after, a bot comments a preview of every mood and the automatic check results. If something is wrong, edit the issue with a new zip and the same comment is redrawn.
4. Once a maintainer approves it, it goes straight into the gallery and the issue closes. The issue number becomes the character's id.

### 2D 캐릭터 조건 / 2D characters

- 파일 이름: `idle`(필수), `working`, `done`, `ask`, `error`, `pet`, `poke` + `.png` / `.webp` / `.gif`
- 투명 배경 (테두리가 비어 있어야 합니다), 한 장에 8MB, 한 변 4096px 이하
- 모든 그림은 idle과 같은 캔버스 크기를 권장합니다

- File names: `idle` (required), `working`, `done`, `ask`, `error`, `pet`, `poke` + `.png` / `.webp` / `.gif`
- Transparent background (the border must be clear), up to 8MB each, at most 4096px per side
- Every image should share idle's canvas size

### 3D 캐릭터 조건 / 3D characters

- `.vrm` 모델 하나. 앱의 공유 버튼이 모델만 zip에 넣고, 모션 파일(`.vrma`)은 넣지 않습니다
- 모델 정보(VRM meta)가 재배포를 허용해야 합니다. VRM 1.0은 `allowRedistribution`, VRM 0.x는 `Redistribution_Prohibited` 가 아닌 라이선스
- GitHub 첨부 한도 때문에 zip은 25MB 이하
- 모델 파일은 저장소가 아니라 `models` 릴리스에 `<id>.vrm` 으로 보관하고, `characters/<id>/` 에는 정보와 카드 이미지만 둡니다

- One `.vrm` model. The app's share button puts only the model in the zip, no motion files (`.vrma`)
- The model's own info (VRM meta) must allow redistribution: `allowRedistribution` in VRM 1.0, a license other than `Redistribution_Prohibited` in VRM 0.x
- The zip must be 25MB or less, GitHub's attachment limit
- The model is kept as the `<id>.vrm` asset of the `models` release, not in the repo; `characters/<id>/` holds only its info and card image

## 라이선스 / Licenses

캐릭터마다 제출자가 고른 라이선스를 따릅니다 (`characters/<id>/manifest.json` 의 `license`).

Each character carries the license its submitter chose (`license` in `characters/<id>/manifest.json`).

| id | 뜻 / Meaning |
|---|---|
| `CC0-1.0` | 조건 없이 자유롭게 / No conditions |
| `CC-BY-4.0` | 출처 표시 / Attribution |
| `CC-BY-NC-4.0` | 출처 표시, 비상업 / Attribution, non-commercial |
| `gallery-only` | 갤러리 배포만 허용, 다른 곳에 재배포 금지 / Gallery only, no redistribution elsewhere |

## 메인테이너 / Maintainers

- 제출 이슈가 열리거나 수정되면 `Preview submission` 워크플로가 미리보기를 그려 `previews` 릴리스에 `<이슈 번호>.webp` 로 올리고 댓글로 보여 줍니다. 커밋이 아니라 히스토리에 남지 않고, 승인되지 않은 채 닫힌 이슈의 미리보기는 지워집니다. zip에 `.vrm` 모델이 들어 있으면 `renderer/` 가 앱과 같은 방식으로 모델을 그립니다.
- 미리보기를 보고 제출 이슈에 `approved` 라벨을 붙이면 `Import submission` 워크플로가 zip을 다시 검사하고, `characters/<이슈 번호>/` 와 새로 만든 `index.json` 을 main에 바로 커밋한 뒤 이슈를 닫습니다. 검사에 실패하면 이슈에 이유를 남기고 라벨을 뗍니다. 라벨은 분류(triage) 이상 권한이 있는 사람만 붙일 수 있습니다.
- 반려하려면 이슈를 닫습니다. 어떤 이유로 닫든, 갤러리에 등록되지 않은 제출이면 미리보기와 이미 올린 3D 모델이 지워집니다. 제출자가 스스로 닫아도 같습니다. 문제가 있는 제출은 닫은 다음 이슈를 지우면 본문과 댓글까지 사라집니다.
- 직접 연 PR은 `Validate` 워크플로가 검사합니다. 로컬에서는 `pip install -r scripts/requirements.txt` 후 `python -m unittest discover -s tests` 와 `python scripts/gallery.py validate` 로 같은 검사를 돌릴 수 있습니다.

- When a submission issue is opened or edited, the `Preview submission` workflow draws a preview, uploads it to the `previews` release as `<issue number>.webp` and shows it in a comment. Being no commit, it leaves no history; the preview of an issue closed without approval is deleted. When the zip holds a `.vrm` model, `renderer/` draws it the way the app does.
- After looking at the preview, adding the `approved` label to a submission issue makes the `Import submission` workflow check the zip again, commit `characters/<issue number>/` and the rebuilt `index.json` straight to main, and close the issue. When the check fails, it comments the reasons on the issue and removes the label. Only people with triage access or more can add labels.
- To reject a submission, close the issue. However it is closed, a submission not in the gallery loses its preview and any 3D model already uploaded, even when the submitter closes it. For an offending submission, close the issue first and then delete it to remove its body and comments too.
- PRs opened by hand are checked by the `Validate` workflow, and merging one makes the `Index` workflow rebuild `index.json`. Locally, after `pip install -r scripts/requirements.txt`, run `python -m unittest discover -s tests` and `python scripts/gallery.py validate`.
