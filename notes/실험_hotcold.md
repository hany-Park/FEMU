# hot/cold 분리 실험

작성: 2026-11-12 · 갱신: 2026-11-17 (서버 파일럿·로컬 비교 결과와 분석, 선배 답변, 과제 요구사항 대조: 1·2·4·5·6·7절 / 과제 예시 워크로드: 3절), 2026-11-25 (hotcold2 구현, zipf·과제 job 결과와 해석, 그래프 스크립트: 1·3·5·6.5~6.8·7절), 2026-12-20 (N 비교, hotcold1 과제 job, line별 erase 횟수 측정, hotcold3, 시뮬레이터 비교와 다음 후보: 1·4·5·6.8~6.13·7절) · 진행 상황 전체는 `notes/FEMU_진행상황.md`, 이 문서는 hot/cold 실험의 설계·실행 방법·결과만 다룸.

## 1. 브랜치와 역할

- **실험 코드는 `exp/*` 브랜치, 문서와 실험 스크립트는 `ftl-test`.** `exp/*`에서는 `notes/`를 고치지 않음 (세 브랜치가 같은 파일을 갖고 있어서, 한쪽만 고치면 갈라지고 merge 때 충돌함).
- 측정용 코드(카운터, 스냅샷)는 **항상 `exp/baseline`에 먼저 커밋하고 hot/cold 브랜치에 merge**함. 두 쪽의 측정 방법이 같아야 비교가 됨.
- 분류 규칙을 바꾸는 새 실험은 `exp/hotcold2`, `exp/hotcold3` …으로 `exp/baseline`(또는 `exp/hotcold1`)에서 만듦.

| 브랜치 | 커밋 | 내용 |
|---|---|---|
| `exp/baseline` | `383cb5044` | 9.0.1 FTL + 카운터 (사용자 작성): `host_write_pages`, `gc_write_pages`, `gc_count`, `erase_count`(블록 단위), WAF |
| | `cecdf2320` | 스냅샷 명령 (사용자 작성): flip `cdw10=8` → `ftl_print_stats("SNAPSHOT")`, 주기 출력(10만 페이지마다 `STATS`)을 덮어쓰기 `if` 밖으로 옮김 |
| `exp/hotcold1` | `f980c7c00` → `8d00e3819` | Claude가 만든 참고 구현과 그 revert (사용자가 직접 따라 치기 위해 되돌림, 답 맞춰보기용으로 기록에 남김) |
| | `75dd49abf` | 사용자 구현: 10.1 `hot_cold_sep` 규칙 |
| | `3650f6880` | `exp/baseline` merge (스냅샷 코드 반영) |
| `exp/hotcold2` | `3650f6880` | 빈도 기반 분류용으로 hotcold1에서 시작 |
| | `ba8081bcd` | 사용자 구현 (11/21, Claude 검토): LPN별 쓰기 횟수 `wcnt`(`uint8_t`, 255에서 멈춤). `wcnt ≥ HOT_THRES`(2)면 hot. 호스트 `DECAY_PAGES`(= `tt_pgs × 3/16`, 노출 용량의 1/4)페이지마다 전체를 절반으로 줄임. 배치는 hotcold1과 같음 (hot → `hot_wp`, cold·GC → `wp`). 11/21 push |

| `exp/baseline` | `fb17ebb8c` | line별 erase 횟수 (사용자 작성, 12/19): `struct line`에 `ec`, `mark_line_free()`에서 증가. 통계 블록에 `ec_min`·`ec_max`·`ec_mean`·`ec_std` 추가. hotcold1(`b02ed4e6d`)과 hotcold2(`caf09da12`)에 merge함 |
| `exp/hotcold3` | `d009af371` | 사용자 구현 (12/20), hotcold2에서 시작. `HOT_THRES` 4, `get_next_free_line()`이 free list의 맨 앞 대신 **`ec`가 가장 작은 free line**을 고름 (같으면 먼저 들어온 것). hot/cold/GC 구분 없이 같은 규칙 |

- 이름 주의: 12/19까지는 "EC를 판별에 쓰는 것"을 hotcold3, "line 선택에 쓰는 것"을 hotcold4로 부를 계획이었으나, 먼저 만든 **line 선택이 hotcold3**가 됨.

`exp/hotcold1`이 baseline과 다른 곳 (`git diff exp/baseline exp/hotcold1 -- hw/`):
- `ftl.h`: `struct ssd`에 `hot_wp` 추가.
- `ftl.c`: `ssd_advance_write_pointer`, `get_new_page`가 write pointer를 인자로 받음 (GC 호출은 `&ssd->wp`). `ssd_hot_wp()`가 처음 쓸 때 free line을 가져오고 없으면 `wp`로 대체. `ssd_write`에서 `bool hot = mapped_ppa(&ppa)`로 분류해 hot은 `hot_wp`로 씀. `hot_write_pages` 카운터.
- 분류 기준을 바꾸는 실험은 `bool hot = ...` 한 줄만 바꾸면 됨.

## 2. 10.1 hot/cold 규칙과 예상 (추정)

- 10.1 규칙: 이미 매핑된 LPN을 다시 쓰면 hot, 처음 쓰면 cold. hot은 별도 write pointer, GC 이동은 기본 write pointer (10.1 `ftl-map.c:62-71`, `ftl-line-gc.c:300-325, 606-610`).
- **장치를 한 번 채운 뒤에는 호스트 쓰기가 사실상 전부 hot이 됨.** 그래서 실제로 갈리는 것은 "호스트가 쓴 데이터(`hot_wp`)"와 "GC가 옮긴 데이터(`wp`)"임.
- 예상 (측정 전, 코드로 추론한 것):
  - `uniform`에서는 차이가 작고, 치우친 워크로드(`zone80`, `zone95`)에서 WAF 차이가 날 것.
  - 측정 구간의 `hot_ratio`(Δhot / Δhost)는 1에 가까울 것. 이 값으로 분류가 실제로 동작하는지 확인하고, `hotcold2`(분류 기준 개선)의 근거로 씀.
- **11/13 로컬 결과로 확인**: `hot_ratio`는 정확히 1.0이었음. 하지만 `zone80`에서도 WAF 차이가 거의 없었음 (7.97 → 7.94). 위 예상 중 "치우친 워크로드에서 WAF 차이"는 맞지 않았고, 이유는 6.3절 (GC 75에서는 WAF가 약 8로 고정됨).

## 3. 실험 설계

| 구분 | 내용 |
|---|---|
| 바꾸는 것 | FTL 버전(`baseline`, `hotcold1`), 워크로드(`uniform`, `zone80`, `zone95`) |
| 고정 | 서버 geometry(`run-blackbox-server.sh`: NAND 64GB, 노출 48GB, line 1024개, GC 75/95%), VM `-m 4G -smp 4`, fio 4KB·QD32·seed 1234 |
| FTL 지표 | WAF, `gc_write_pages`, `gc_count`, `erase_count`, `hot_ratio` (측정 구간 차분) |
| fio 지표 | IOPS, 대역폭, 평균·p99·p99.9 완료 지연 (`measure.json`) |

워크로드 (측정 구간은 모두 4KB 랜덤 쓰기, 분포만 다름):

| 이름 | fio 옵션 | 의미 |
|---|---|---|
| `uniform` | `--random_distribution=random` | 대조군 |
| `zone80` | `zoned:80/20:20/80` | 쓰기 80%가 LBA 20%에 몰림 |
| `zone95` | `zoned:95/5:5/95` | 더 치우친 경우 |
| `zipf` (11/21 추가) | `zipf:0.99`, 16k, QD128, 범위 94% | 과제 분포를 통제 조건으로 (사전 채움 + 같은 양 측정) |
| `zipf08`, `zipf12` (11/21) | `zipf:0.8`, `zipf:1.2` | 치우침을 약하게/강하게 |
| `assign` (11/25 추가) | 과제 job 그대로: `zipf:0.99`, 16k, QD128 × 32 job, 45G, 1시간 | 사전 채움·warmup 없음. job 전후 스냅샷 2개 |

**과제 PDF의 예시 워크로드 (11/17 확인)**: 위 설계(11/12)와 조건이 다름.

```ini
[global]
filename=/dev/nvme0n1
direct=1
time_based=1
runtime=3600
group_reporting=0
ioengine=libaio
rw=randwrite
iodepth=128
numjobs=32
size=45G

[test]
bs=16k
random_distribution=zipf:0.99
```

| 항목 | 과제 예시 | 지금 설계 (`run_one.sh:49`) |
|---|---|---|
| 분포 | `zipf:0.99` (PDF에 "zipf, pareto 등, theta"를 바꿔 볼 수 있다고 적혀 있음) | `random`, `zoned` 80/20, 95/5 |
| 블록 크기 | 16k (4페이지) | 4k (1페이지) |
| 동시성 | `iodepth=128` × `numjobs=32` | QD32, job 1개 |
| 쓰는 범위 | `size=45G` (노출 48GB 중 약 94%) | 노출 용량 100% |
| 길이 | 시간 기준 1시간 (`runtime=3600`) | 쓰기 양 기준 (`io_size=CAP`) |
| 사전 채움 | 예시에는 없음 | 순차 쓰기로 100% 채움 |

- **6.3절 분석의 전제가 바뀜 (계산·추정)**: 6.3절의 "GC 75에서 WAF 약 8 고정"은 노출 공간 100% 사용과 4KB 쓰기를 전제로 함.
  - 쓰는 범위가 45GB면 데이터가 line 약 720개를 차지함 (768 × 45/48). 배경 GC 기준(256)을 빼면 여유 line이 약 48개 생김 (1024 − 256 − 720). 지금 설계에서는 0개임.
  - `zipf:0.99`는 쓰기가 아주 적은 LBA에 강하게 몰리는 분포임. hot 데이터만 모은 line은 닫힐 때 invalid가 이미 2,048개를 넘을 수 있음. 그러면 hot/cold 분리의 효과가 GC 75에서도 보일 수 있음.
  - 따라서 과제 워크로드로 baseline과 hotcold1을 다시 측정해야 함.
- 로컬(노출 6GB)에서는 같은 비율로 `size`를 줄임: 6GB × 45/48 ≈ 5.6GB (`5760m`). 이때 여유 line은 128 − 32 − 90 = 6개 (계산).
- `run_one.sh`는 4k·QD32·100%를 직접 적어 두고 있어서(`run_one.sh:49`), 과제 워크로드를 쓰려면 고쳐야 함. ~~11/17 기준 아직 안 고침.~~ → 11/21 `zipf` 워크로드, 11/25 `assign` 워크로드를 추가함 (위 표).

실행 1회 (`exp-scripts/run_one.sh`):

```
FEMU 새로 시작 (FTL 상태·카운터 0)
 → fill    : 순차 쓰기로 노출 용량 100% (bs=1M, QD32)      → 스냅샷 S0
 → warmup  : 측정과 같은 워크로드, CAP(기본 48g)만큼       → 스냅샷 S1
 → measure : 같은 워크로드, CAP만큼 (fio JSON 저장)        → 스냅샷 S2
 → 게스트 종료, FEMU 로그 복사
WAF = (Δhost + Δgc) / Δhost,  Δ = S2 − S1
```

- `--norandommap`: 없으면 fio가 한 바퀴 동안 모든 블록을 정확히 한 번씩 써서 진짜 랜덤 덮어쓰기가 아님.
- 반복: 조합마다 3회. FTL 카운터는 seed 고정이라 거의 같을 것으로 예상(exp5 때 3회 동일), 지연·IOPS는 평균±표준편차로 정리.
- 2 버전 × 3 워크로드 × 3회 = 18회. **파일럿 1회로 시간을 먼저 재고** `CAP`·반복 수를 정함.
  - 11/17: 서버에서는 **한 번에 실험 하나만** 돌릴 수 있음 (4절 4번). 파일럿 기준 1회 약 20분이면 18회를 차례로 돌리는 데 약 6시간 (계산). 반복 수나 워크로드를 늘릴 때는 이 시간을 기준으로 정함.

## 4. 서버 준비 (cpslab02)

1. 버전별 worktree와 빌드:
   ```bash
   cd ~/FEMU && git fetch origin
   git worktree add ~/femu-baseline exp/baseline
   git worktree add ~/femu-hotcold1 exp/hotcold1
   # 각 worktree에서
   mkdir -p build-femu && cd build-femu
   cp ../femu-scripts/femu-copy-scripts.sh . && ./femu-copy-scripts.sh . && ./femu-compile.sh
   ```
   - 코드를 고친 뒤에는 그 worktree에서 `git pull` → `build-femu`에서 `make -j$(nproc)`.
   - 11/12: `git worktree add ~/femu-hotcold1`이 한 번 실패해서 빈 `build-femu`만 생긴 적이 있음. `git worktree list`로 확인할 것.
2. 실행 권한 (11/12 기준):
   - KVM: `/dev/kvm` 권한 없음 (`Could not access KVM kernel module: Permission denied`). 관리자에게 `kvm` 그룹 추가를 요청할 수 있음. 추가되면 재접속 후 `run-blackbox-server.sh`에서 `sudo`를 뺀 사본(`run-nosudo.sh`)을 `RUN=./run-nosudo.sh`로 씀.
   - sudo: 한때 `qemu-system-x86_64` 실행이 sudoers에서 거부됐으나, 이후 sudo로 실행 가능해졌다고 함 (사용자 보고). 지금은 원본 `run-blackbox-server.sh`(sudo 포함)로 실행함.
   - **비밀번호는 스크립트·문서에 넣지 않음.** `run_all.sh`가 시작할 때 `sudo -v`로 한 번 입력받고 60초마다 갱신함.
   - **11/12 확인 (서버 출력 기준)**: sudo는 `~/FEMU/build-femu/qemu-system-x86_64` **한 경로만** 허용됨. 그래서:
     - worktree의 `build-femu`로는 실행할 수 없어서, baseline을 `~/FEMU/build-femu`에 다시 빌드함 (`~/femu-baseline`의 소스로 configure). 실행은 `WT_PREFIX=$HOME/ ./run_one.sh FEMU zone80 0` (버전 이름 `FEMU` → 빌드 폴더 `~/FEMU/build-femu`, 결과 폴더 `~/femu-results/FEMU/`).
     - 버전을 바꿀 때마다 `~/FEMU/build-femu`를 그 버전으로 다시 빌드해야 함. `run_all.sh`로 두 버전을 한 번에 돌릴 수 없음.
     - `run_one.sh:59`의 강제 종료 `sudo pkill`이 거부됨 (`not allowed to execute '/usr/bin/pkill ...'`). 게스트가 정상 종료하지 않으면 다음 줄의 대기 루프가 끝나지 않음. **아직 고치지 않음.**
3. 게스트 준비 (VM을 한 번 수동으로 띄운 상태에서, 서버 터미널에서. 이미지가 같으므로 한 번만):
   ```bash
   ls ~/.ssh/id_*.pub || ssh-keygen -t ed25519
   ssh-copy-id -p 8080 femu@localhost
   ssh -p 8080 femu@localhost 'sudo apt update && sudo apt install -y fio nvme-cli && echo "femu ALL=(ALL) NOPASSWD:ALL" | sudo tee /etc/sudoers.d/femu'
   ssh -p 8080 femu@localhost 'sudo -n true && which fio nvme && echo READY'
   ssh -p 8080 femu@localhost 'sudo poweroff'
   ```
   - **11/12 완료** (서버). `sudo`가 비밀번호를 물어야 하는 명령(위 세 번째 줄)은 터미널이 필요해서 `ssh -t -p 8080 ...`로 실행해야 함. `-t` 없이 하면 `sudo: a terminal is required to read the password`로 실패함.
4. **동시에 하나만 실행 (11/17 갱신)**. 이유는 세 가지:
   - **디스크 한도 (사용자 확인, 11/17)**: 서버 RAM(251GB)과 별개로, 우리가 FEMU에서 쓸 수 있는 **디스크(에뮬레이트 SSD) 크기는 64GB**로 제한됨. 서버 구성(`run-blackbox-server.sh`)이 NAND 64GB라서 한 번에 한도를 다 씀 → 동시에 두 개를 띄울 수 없음.
     - 참고 (코드): FEMU는 에뮬레이트 SSD의 데이터를 호스트 파일이 아니라 호스트 메모리에 둠 (`memsz` → `init_dram_backend`, femu.c:544-546). 그래서 64GB는 서버 디스크 사용량이 아니라 FEMU 장치 크기에 대한 한도로 이해함.
   - 두 버전이 같은 게스트 이미지와 8080 포트를 씀. `run_one.sh`는 이미 떠 있는 FEMU가 있으면 시작하지 않음.
     - 12/19 변경 (`77942b13f`): 서버의 게스트 ssh 포트를 **23080**으로 바꿈 (로컬은 8080 그대로). `SSH_PORT`로 바꿀 수 있음. `run_one.sh`는 실행 스크립트에서 포트를 읽고 그 포트로 자기 게스트를 찾으므로, 다른 사용자의 FEMU 때문에 막히거나 그것을 종료하지 않음. 위 3번의 `-p 8080`은 서버에서 `-p 23080`.
   - sudo가 `~/FEMU/build-femu` 한 경로만 허용해서, 그 경로에는 한 번에 한 버전만 빌드되어 있음.
   - 그래서 자동화하더라도 **버전 단위로 차례로** 돌림:
     1. `~/FEMU/build-femu`를 실험할 버전으로 다시 빌드
     2. `VARIANTS=FEMU WT_PREFIX=$HOME/ ./run_all.sh`로 그 버전의 워크로드 × 회차를 모두 실행 (tmux 안에서)
     3. 결과 폴더 `~/femu-results/FEMU`를 버전 이름(`baseline`, `hotcold1` …)으로 바꿈 (안 바꾸면 다음 버전 결과와 섞임)
     4. 다음 버전으로 1번부터 반복
   - 이 방식에서는 `run_all.sh`의 "회차를 바깥 루프에 두어 서버 상태 변화를 두 버전에 고르게 섞는" 효과가 없음. 버전 사이 시간 차이가 생기므로, 같은 날 연달아 돌리고 실행 시각을 기록해 둠.
   - 파일럿 결과는 본 실험 전에 다른 폴더로 옮겨 둠 (`parse.py`가 결과 폴더 아래를 모두 읽음).

## 5. 스크립트 (`exp-scripts/`, `ftl-test`)

버전과 무관한 도구라 `ftl-test`에 한 벌만 둠. 서버에서는 `~/FEMU`(메인 clone)를 `ftl-test`로 두고 실행.

| 파일 | 하는 일 |
|---|---|
| `run_one.sh <버전> <워크로드> <회차>` | FEMU 시작 → 게스트 부팅 대기 → fill/warmup/measure + 스냅샷 3개 → 종료 → `~/femu-results/<버전>/<워크로드>/rep<회차>/`에 `fill.json`, `warmup.json`, `measure.json`, `femu.log` 저장. 실패해도 게스트를 끄고 로그를 남김 |
| `run_all.sh` | 모든 조합을 **하나씩 차례로** 실행 (회차를 바깥 루프에 두어 시간에 따른 서버 상태 변화가 두 버전에 고르게 섞이게 함). `VARIANTS`, `WORKLOADS`, `REPS`로 범위 조정. 서버에서는 sudo 경로·디스크 한도 때문에 `VARIANTS=FEMU`로 버전 하나씩만 돌림 (4절 4번) |
| `parse.py <결과 폴더>` | 실행마다 CSV 한 줄: 측정 구간 FTL 차분(마지막 스냅샷 − 직전 스냅샷: 일반 S2−S1, `assign`은 S1−S0)과 fio 지표 |
| `run_assign.sh` (11/25) | 서버 전용. baseline과 hotcold2를 차례로 `assign`으로 실행하고 `parse.py`까지. 빌드는 `~/FEMU/build-femu-<버전>`에 두고 실행할 버전만 `build-femu`로 이름을 바꿈 (sudo 경로 제약). `build-femu/.variant`에 현재 버전 기록, 이름표와 빌드(hot 카운터 유무)가 다르면 멈춤. `DRY=1`이면 점검만 |
| `plot_waf.py` (11/25) | `femu.log`의 `STATS`로 **x축 = 호스트 쓰기 양** 그래프(SVG)와 CSV. 위: 누적 WAF, 아래: 직전 `--window`(기본 20GiB) 구간 WAF. 외부 패키지 없이 동작 |
| `build_nsweep.sh` (12/09) | hotcold2를 `HOT_THRES` 값마다 `~/FEMU/build-femu-hotcold2-N<N>`에 빌드하고 소스를 원래대로 되돌림 |
| `plot_waf.py` 추가 옵션 (12/20) | `--at 700`(그 지점의 값을 표시), `--colors`(버전마다 색 고정), `--note` |
| `plot_ec.py` (12/20) | `ec_max`와 `ec_std`를 호스트 쓰기 양에 따라 그림 (SVG + CSV). `fb17ebb8c` 이후 빌드의 로그가 필요함 |

환경 변수: `RUN`(기본 `./run-blackbox-server.sh`), `CAP`(기본 `48g`), `WT_PREFIX`(기본 `~/femu-`), `RESULTS`(기본 `~/femu-results`). 11/21~25 추가: `DIST`, `BS`, `FOOT`(범위), `QD`(워크로드 기본값을 덮어씀), `RUNTIME`·`NJOBS`(`assign`만, 기본 3600·32), `LABEL`(결과 폴더 이름. 서버처럼 빌드 폴더와 버전 이름이 다를 때). 실행마다 결과 폴더에 `params.txt`(설정)가 남음.

```bash
# 서버: 파일럿 1회 (시간 측정)
cd ~/FEMU/exp-scripts && ./run_one.sh baseline zone80 0

# 서버: 전체 (tmux 안에서)
tmux new -s exp
cd ~/FEMU/exp-scripts && ./run_all.sh 2>&1 | tee run_all.log

# 결과 정리
python3 parse.py ~/femu-results > results.csv

# 로컬 디버깅 (작은 크기, 로컬에도 같은 방식으로 worktree를 만든 경우)
CAP=1g RUN=./run-blackbox-local.sh ./run_one.sh baseline uniform 0
```

검증 상태: 11/12에는 `bash -n` 문법 검사와 가짜 로그로 `parse.py` 동작만 확인했음. **11/12 서버 파일럿, 11/13 로컬 실행에서 실제로 동작함** (스냅샷 3개, `parse.py` 집계 정상. 6절). 남은 문제는 서버의 `sudo pkill` 거부 (4절).

## 6. 결과

### 6.1 서버 파일럿 (11/12, `exp/baseline`, `zone80`, rep0)

설정은 3절 그대로 (NAND 64GB, 노출 48GB, line 1024개, GC 75/95, `CAP=48g`). 실행 방법은 4절의 sudo 제약 참고.

| 지표 (측정 구간 S2−S1) | 값 |
|---|---|
| WAF | **7.98** |
| host / gc_write 페이지 | 12,582,912 / 87,822,336 |
| gc_count / erase 블록 | 6,126 / 392,064 |
| IOPS / 대역폭 | 22.1K / 90.4MB/s |
| 평균 / p99 지연 | 1.43ms / 55.8ms |
| 걸린 시간 | fill 41초, warmup 8분 52초 (1회 약 20분, 사용자 보고) |

### 6.2 로컬 비교 (11/13, `zone80`, rep0)

- 설정: `run-blackbox-local.sh` (NAND 8GB, 노출 6GB, line 128개, GC 75/95 → free ≤ 32 / ≤ 6), 측정 구간 6GiB (host 1,572,864페이지).
- 빌드: 로컬 worktree `~/femu-baseline`, `~/femu-hotcold1`의 `build-femu` (11/13). 로컬 KVM이 다시 동작해서 로컬에서 실행함.
- 결과 폴더: `~/femu-results/{baseline,hotcold1}/zone80/rep0/`. 두 `femu.log` 모두 스냅샷 3개, `STATS` 47줄.
- 표는 11/17에 `parse.py ~/femu-results`로 다시 집계한 값. (`exp-scripts/results.csv`는 커밋 안 한 파일이고 baseline 한 줄만 들어 있음.)

| 지표 (측정 구간) | baseline | hotcold1 |
|---|---|---|
| WAF | 7.9727 | 7.9362 |
| hot_ratio | 0 (카운터 없음) | **1.0000** |
| gc_write 페이지 | 10,967,040 | 10,909,696 |
| gc_count / erase 블록 | 765 / 48,960 | 761 / 48,704 |
| IOPS | 24,102 | 24,425 |
| 평균 / p99 / p99.9 지연 (µs) | 1,314 / 56,361 / 58,458 | 1,297 / 56,885 / 57,410 |

- 1회 실행이라 차이(WAF 0.5% 미만)가 의미 있는지는 반복이 필요함. 다만 6.3절 이유로 GC 75에서는 차이가 날 여지가 거의 없음.
- 로컬 수치는 동작 확인용임 (2.1절 원칙: 발표 수치는 서버 결과). 로컬과 서버 모두 WAF가 약 8로 같은 현상을 보임.

### 6.3 분석: GC 75에서는 WAF가 약 8로 고정됨

**코드로 확인한 사실** (9.0.1, `ad2d9fc71`):
- 배경 GC는 `free_line_cnt <= gc_thres_lines`일 때 요청 하나를 처리한 뒤 한 번 돎 (ftl.c:7-9, 998-999). `gc_thres_lines = (int)((1 - 0.75) × tt_lines)` (ftl.c:279-280) → 서버 256, 로컬 32.
- greedy는 배경 GC에서 victim의 `ipc < pgs_per_line/8`(= 2,048)이면 회수하지 않음 (ftl.c:678).

**측정으로 확인한 사실**: 세 실행 모두 `gc_write / gc_count = 14,336 = 16,384 − 2,048`. 즉 victim line은 **invalid가 정확히 2,048개(line의 1/8)일 때** 회수됐고, WAF = 16,384 / 2,048 = 8에 가까움.

**해석 (계산과 추정)**:
- OP 25%와 배경 GC 기준 25%가 같음. 노출 공간을 100% 채우면 데이터가 line 768개(서버)를 차지해서, free line이 항상 기준(256) 이하가 됨 → 배경 GC가 계속 켜져 있음.
- 4KB 랜덤 쓰기 하나는 invalid 페이지 하나를 만듦. invalid가 쌓이자마자 어떤 line이든 2,048개가 되는 순간 회수되므로, **데이터를 어떻게 배치하든(hot/cold 분리) WAF는 약 8에 머묾.** 예외는 line이 닫힐 때 이미 invalid가 2,048개를 넘는 경우(아주 hot한 데이터만 모은 line)뿐임.
- 배경 GC가 시작되기 전의 여유 line ≈ `tt_lines − gc_thres_lines − 768 × f` (f = 노출 공간 중 실제로 쓰는 비율). GC 75, f = 1이면 여유가 0임. 여유를 만들려면 GC 기준을 올리거나(예: 90), 워크로드가 쓰는 범위(f)를 줄여야 함.
- 따라서 빈도 기반 분류(hotcold2)로 바꿔도, GC 75 + 100% 채움 조건에서는 WAF가 약 8 근처일 가능성이 큼 (추정, 실험으로 확인 필요).
- p99 약 55.8ms는 GC 1회가 LUN 하나를 점유하는 시간과 비슷함: valid 14,336 / LUN 64 = 224페이지 × (읽기 40 + 쓰기 200µs) + erase 2ms ≈ 55.8ms (계산).

### 6.4 선배 답변 (11/17 기록, 사용자 전달)

1. GC threshold는 **원칙적으로 바꾸지 않고**, 다른 방법으로 WAF를 개선하는 과정을 경험하도록 설정한 것임. 높게 설정하면 기본 WAF는 줄일 수 있음. 어려우면 바꿔서 해도 됨.
2. 결과는 baseline과 ours의 WAF 변화를 **시간에 따른 꺾은선 그래프**로 나타내면 됨.

→ 6.3절 분석상 GC 75를 유지하려면 배치만 바꾸는 것으로는 부족하고, GC 동작(victim 선택, GC가 옮기는 데이터의 배치, free line 선택 등)이나 워크로드 범위도 함께 봐야 함 (추정). 7절 참고.

### 6.5 로컬 zipf: baseline vs hotcold2 (11/21, rep0)

설정: `run-blackbox-local.sh`(노출 6GB), `zipf` 워크로드(`zipf:0.99`, 16k, QD128, 범위 94%), `CAP=6g`. 결과는 로컬 `~/femu-results/{baseline,hotcold2}/zipf/rep0/` (저장소에는 없음).

| 지표 (측정 구간) | baseline | hotcold2 (N=2) | 변화 |
|---|---|---|---|
| WAF | 7.634 | 4.975 | −35% |
| hot_ratio | – | 0.743 | |
| gc_write / gc_count / erase 블록 | 10,434,574 / 732 / 46,848 | 6,252,138 / 476 / 30,464 | −40% / −35% / −35% |
| IOPS / 평균 / p99 지연 | 7,939 / 16.1ms / 123ms | 12,215 / 10.5ms / 90ms | |

- GC 1회당 옮긴 유효 페이지: 14,255 vs 13,135 → 회수 당시 invalid 약 2,129개(13%) vs 3,249개(20%) (계산).
- `hot_ratio` 0.743은 사전 계산(N=2, window = 노출 용량 1/4일 때 hot 쓰기 약 70%)과 비슷함 → 빈도 분류가 의도대로 동작함.

### 6.6 서버 zipf 통제 실험 (11/21)

설정: 서버(노출 48GB, GC 75/95), `zipf` 워크로드, `CAP=48g`(사전 채움 45GB → warmup 48GB → 측정 48GB). hotcold2 3회, baseline 1회. 결과는 서버 `~/femu-results/hotcold2/zipf/`, `~/femu-results/baseline-zipf/zipf/` (저장소에는 없음).

| 지표 (측정 구간) | baseline | hotcold2 (N=2) | 변화 |
|---|---|---|---|
| **WAF** | **7.877** | **5.787** | **−26.5%** |
| hot_ratio | – | 0.763 | |
| gc_write | 86,527,608 | 60,234,938 | −30.4% |
| gc_count / erase 블록 | 6,046 / 386,944 | 4,450 / 284,800 | −26.4% / −26.4% |
| IOPS | 7,596 | 10,130 ~ 10,342 | +33 ~ 36% |
| 평균 / p99 / p99.9 지연 | 16.8 / 113.8 / 168.8ms | 12.4 / 111.7 / 약 115ms | −26% / −2% / −31% |

- **hotcold2 3회의 FTL 지표(WAF, gc, erase, hot)가 완전히 같음.** fio 시드 고정 + FTL이 결정적이기 때문. 바뀌는 것은 IOPS·지연뿐 → WAF 비교만 할 때는 1회로 충분함.
- GC 1회당 옮긴 유효 페이지: 14,312 vs 13,536 → 회수 당시 invalid 2,072개(12.6%) vs 2,848개(17.4%) (계산). baseline은 범위를 94%로 줄여도 여전히 1/8(2,048) 근처에서 회수됨 (6.3절과 같은 현상).
- p99가 거의 같은 이유 (추정): GC 1회 비용(LUN당 옮길 페이지 224 vs 211)이 비슷해서. GC 횟수가 줄어든 효과는 p99.9에서 보임.

### 6.7 서버 과제 job 그대로 (11/25, `run_assign.sh`, rep1)

설정: `assign` 워크로드 = 과제 job 그대로 (`zipf:0.99`, 16k, QD128 × 32 job, `size=45G`, `runtime=3600`, 사전 채움 없음). 실행 당시 다른 사용자(`embery`)의 FEMU 5개가 동시에 실행 중이었음 (포트 18081~18085, load average 약 27/64). WAF·GC·erase는 FTL 계산이라 영향 없고, IOPS·지연만 영향 가능.
결과 파일: `exp-results/server/{baseline,hotcold2}/assign/rep1/` (`femu.log`, `measure.json`, `params.txt`). 그래프: `exp-results/figures/waf_assign_server.svg` (+ `.csv`).

| 지표 (1시간 전체) | baseline | hotcold2 | 변화 |
|---|---|---|---|
| WAF (1시간 누적) | 5.028 | 4.308 | −14.3% |
| 1시간 동안 쓴 양 | 191.1M 페이지 (729GiB) | 224.3M 페이지 (856GiB) | +17.4% |
| hot_ratio | – | 0.576 | |
| gc_count / erase 블록 | 57,888 / 3,704,832 | 58,223 / 3,726,272 | 거의 같음 |
| 1GiB 쓸 때마다 erase | 5,081 | 4,355 | −14.3% |
| IOPS | 13,271 | 15,575 | +17.4% |
| 평균 / p99 / p99.9 지연 | 308 / 893 / 1,166ms | 262 / 633 / 709ms | −15% / −29% / −39% |

**시계열 (x = 호스트 쓰기 양, `plot_waf.py`)**:

| 호스트 누적 쓰기 | 100GiB | 200 | 300 | 400 | 500 | 600 | 700 | 끝 |
|---|---|---|---|---|---|---|---|---|
| baseline 누적 WAF | 1.23 | 1.73 | 2.34 | 3.03 | 3.75 | 4.41 | 4.91 | 5.02 (729GiB) |
| hotcold2 누적 WAF | 1.05 | 1.44 | 1.88 | 2.38 | 2.87 | 3.32 | 3.75 | 4.30 (856GiB) |
| baseline 20GiB 구간 WAF | 1.59 | 2.74 | 4.16 | 5.73 | 7.19 | 7.87 | 7.81 | 8.07 |
| hotcold2 20GiB 구간 WAF | 1.18 | 2.17 | 3.22 | 4.25 | 5.16 | 5.94 | 6.48 | 7.12 |

**해석**:
- **1시간 안에 안정 상태에 도달하지 못함.** 처음에는 "장치 용량의 15배 이상을 써서 안정 상태"라고 해석했으나 틀렸음 (시계열로 정정, 11/25). 구간 WAF가 1시간 내내 올라감.
  - 두 버전 모두 첫 GC는 호스트 48.1GiB 지점 (OP를 다 쓴 시점, line 768개와 일치).
  - baseline은 약 600GiB부터 구간 WAF 7.8~8.1에서 멈춤 → 결국 6.3절의 "약 8 고정"에 도달.
  - hotcold2는 끝(856GiB)에서도 7.1로 계속 올라가는 중. 어디서 멈출지는 이 데이터로 모름.
  - 천천히 올라가는 이유 (추정): 사전 채움이 없어서, zipf로 처음 쓰이는 LBA가 계속 늘어나며 유효 데이터가 1시간 내내 조금씩 쌓임.
- **1시간 누적 WAF(−14%)는 hotcold2에 불리한 비교.** 시간 기준이라 hotcold2가 17% 더 썼고, 더 쓴 구간이 WAF가 높은 뒤쪽임. **같은 700GiB 지점에서는 누적 WAF 4.91 vs 3.75(−23%)**, 직전 구간 WAF 7.81 vs 6.48(−17%).
  → 시간 대신 **호스트 쓰기 양을 x축**으로 그려야 공정함. 선배가 요청한 "시간에 따른 WAF 그래프"도 이 축으로 그림.
- **통제 실험(−27%)보다 효과가 작은 이유 (추정)**: `hot_ratio`가 0.763(job 1개) → 0.576(job 32개). fio는 job마다 시드가 달라서 zipf의 hot 위치가 job마다 다를 수 있고(fio 소스 미확인), 32개를 합친 분포가 덜 치우침 → hot/cold 분리 이득이 줄어듦.
- **지연이 수백 ms인 이유 (계산)**: 동시에 대기하는 요청 = 32 × 128 = 4,096개. 평균 지연 ≈ 4,096 ÷ IOPS → baseline 0.309초, hotcold2 0.263초로 측정값과 거의 정확히 맞음. 평균 지연은 대기 시간이고 처리량에 반비례함.
- **수명**: 같은 양을 쓸 때 erase 14% 감소 (1시간 기준). ~~블록별 erase 분포(최대값)는 아직 측정 안 함.~~ → 12/19 측정 (6.11절).

### 6.8 종합 (11/25)

| 조건 (서버) | baseline WAF | hotcold2 WAF | 감소 | 비교 방식 |
|---|---|---|---|---|
| 통제: 사전 채움, 48GB 측정 (6.6) | 7.88 | 5.79 | −27% | 같은 양, 안정 상태 |
| 과제 그대로, 1시간 누적 (6.7) | 5.03 | 4.31 | −14% | 같은 시간 (쓴 양 다름) |
| 과제 그대로, 700GiB 시점 누적 (6.7) | 4.91 | 3.75 | −23% | 같은 양 |

- **원리**: 자주 쓰는 데이터를 hot line에 모아 victim line의 invalid 비율이 올라감 (통제: 12.6% → 17.4%, 과제: 18.8% → 22.2%). 그래서 GC가 옮기는 유효 데이터가 줄어듦. **GC threshold 75는 그대로**임 (선배 답변 1과 맞음).
- **발표 흐름 제안**: 통제 조건에서 효과 확인(−27%) → 과제 조건에서도 개선 유지(같은 쓰기 양에서 −23%) → 시계열 그래프로 차이가 커지는 과정 제시.
- **아직 말할 수 없는 것** (11/25 기준. 12/20에 1·2·4는 해결: 6.9~6.11절, 5는 일부 확인: 6.11절, **3은 남음**):
  1. 효과의 원인 분리: hotcold2는 baseline과 (a) 빈도 판단, (b) hot 전용 write pointer(GC 데이터는 `wp`) 두 가지가 다름. 같은 zipf 조건의 **hotcold1**과 비교해야 나눌 수 있음.
  2. N(`HOT_THRES`)의 영향: N=2만 측정.
  3. 과제 job에서 hotcold2의 안정 상태 WAF: 1시간으로는 부족. `RUNTIME`을 늘리거나 사전 채움이 필요.
  4. 블록별 erase 분포 (수명 = 가장 많이 지워진 블록 기준).
  5. 반복: 서버 baseline zipf와 assign은 1회씩 (FTL 지표는 결정적이라 반복해도 같을 것으로 예상, 6.6).

### 6.9 N(`HOT_THRES`) 비교 (12/09, 서버 과제 job, rep1)

결과 파일: `exp-results/server/{hotcold2,hotcold2-N4,hotcold2-N8,hotcold2-N16}/assign/rep1/`. 그래프: `figures/waf_nsweep.svg`.

| | baseline | N=2 | N=4 | N=8 | N=16 |
|---|---|---|---|---|---|
| 700GiB 누적 WAF | 4.90 | 3.75 | **3.68** | 3.70 | 3.74 |
| 700GiB 구간 WAF (직전 20GiB) | 7.75 | 6.49 | 6.36 | 6.35 | 6.43 |
| hot_ratio (1시간) | – | 0.576 | 0.463 | 0.404 | 0.353 |
| victim의 invalid 비율 (1시간) | 18.8% | 22.2% | 22.5% | 22.4% | 22.4% |
| 1시간 누적 WAF / 쓴 양 | 5.03 / 729GiB | 4.31 / 856 | 4.26 / 866 | 4.26 / 865 | 4.28 / 862 |

- **N을 2~16으로 바꿔도 700GiB 누적 WAF 차이는 2% 이내.** `hot_ratio`는 0.58 → 0.35로 크게 줄지만 WAF는 거의 그대로임. 이후 실험은 N=4로 고정.

### 6.10 hotcold1 과제 job: 효과의 원인 나누기 (12/09, rep1)

결과 파일: `exp-results/server/hotcold1/assign/rep1/`. 그래프: `figures/waf_hotcold1.svg` (N2, N4 = hotcold2).

| | baseline | hotcold1 | hotcold2 (N=4) |
|---|---|---|---|
| 700GiB 누적 WAF | 4.90 | 3.98 (−19%) | 3.68 (−25%) |
| 700GiB 구간 WAF | 7.75 | 7.27 (−6%) | 6.36 (−18%) |
| victim의 invalid 비율 (1시간) | 18.8% | 21.2% | 22.5% |

- hotcold1의 20GiB 구간별 `hot_ratio`는 0.74(50GiB) → 0.93(200) → 1.00(700). "이미 매핑됨 = hot" 규칙이라 LBA가 채워질수록 모두 hot이 됨. 구간 WAF도 800GiB에서 7.64로 baseline(약 8)에 가까워짐.
- **해석**: write pointer를 나눈 것만으로 생기는 이득은 주로 초반에 나오고, 뒤쪽에서도 남는 이득은 빈도 판단에서 나옴. hotcold1이 결국 baseline과 같아진다는 것은 추세를 보고 한 추정임.

### 6.11 line별 erase 횟수와 hotcold3 (12/19~20, 서버 과제 job)

한 line의 블록 64개는 항상 함께 erase되므로 line마다 하나만 셈. 결과 파일: `exp-results/server/{baseline,hotcold2-N4}/assign/rep2/`, `hotcold3/assign/rep1/`. 그래프: `figures/waf_hotcold3.svg`, `figures/ec_hotcold3.svg` (`.png`, `.csv`도 있음).

**같은 쓰기 양(700GiB)에서 비교**:

| | baseline | hotcold2 (N=4) | hotcold3 |
|---|---|---|---|
| 누적 WAF | 4.90 | 3.68 (−25%) | 3.68 (−25%) |
| erase 횟수 평균 (line당) | 52.9 | 39.5 (−25%) | 39.5 (−25%) |
| **erase 횟수 최대** | **58** | **53 (−9%)** | **41 (−29%)** |
| erase 횟수 최소 | 49 | 30 | 34 |
| 표준편차 | 1.45 | 3.54 | 1.12 |
| 최대 ÷ 평균 | 1.10 | 1.34 | 1.04 |

**1시간 전체**: 쓴 양 729 / 866 / 866GiB, 누적 WAF 5.03 / 4.26 / 4.26, IOPS 13,274 / 15,754 / 15,756, p99 860 / 650 / 642ms.

![WAF](../exp-results/figures/waf_hotcold3.png)

![line별 erase 횟수](../exp-results/figures/ec_hotcold3.png)

- **hot/cold 분리만 하면 마모가 불균형해짐.** 평균 erase는 25% 줄지만 가장 많이 지워진 line은 9%만 줄어듦. 약 500GiB까지는 hotcold2의 최대값이 오히려 baseline보다 높음 (그래프). 이유 (추정): hot line은 빨리 invalid가 되어 자주 지워지고 cold line은 오래 머묾.
- **EC 기반 line 선택(hotcold3)은 WAF를 바꾸지 않고 최대값만 낮춤.** 어떤 빈 line을 쓰는지는 invalid가 쌓이는 방식과 무관하기 때문. IOPS와 지연도 hotcold2와 같음.
- 두 기법의 역할: **분리 = WAF 감소, EC 기반 선택 = 마모 균등화.** 최대값이 평균보다 4%만 높아서, 수명을 더 늘리려면 이제 WAF를 낮춰야 함.
- 검증: 모든 `STATS` 블록에서 `ec_mean × 1024 = gc_count` (반올림 오차만), `gc_count × 64 = erase_count`. FTL 오류 0.
- 반복: baseline 5.0282 / 5.0270, hotcold2-N4 4.2604 / 4.2609 (rep1 / rep2, 1시간 누적 WAF). job이 32개여도 차이가 0.1% 미만. hotcold3는 1회.
- **표현 주의**: "수명 29% 증가"가 아니라 "같은 양을 쓸 때 **최대 erase 횟수 29% 감소**". 700GiB 시점 값이고 안정 상태가 아님 (hotcold3 구간 WAF가 850GiB에서 6.87로 계속 오르는 중).

### 6.12 시뮬레이터로 규칙 비교 (12/19~20, Claude Code)

서버 구성(line 1024개, GC 75/95, zipf 0.99 × job 32개, 45GB)을 16KB 단위로 흉내 낸 작은 C 프로그램. **FEMU 실행 결과가 아니라 예측**이고, 코드는 저장소에 없음. 값은 시드 3개 평균.

**서버와 비교 (700GiB)**: 세 버전 모두 잘 맞음.

| | WAF 예측 / 서버 | EC 최대 예측 / 서버 | EC 표준편차 예측 / 서버 |
|---|---|---|---|
| baseline | 4.90 / 4.90 | 57.3 / 58 | 1.53 / 1.45 |
| hotcold2 (N=4) | 3.67 / 3.68 | 52.3 / 53 | 3.60 / 3.54 |
| hotcold3 (서버 실행 전에 예측) | 3.67 / 3.68 | 41.3 / 41 | 1.07 / 1.12 |

- **line 선택 규칙**: 처음 생각한 "hot은 EC 최저, cold·GC는 EC 최고"는 EC 최대 69.7로 오히려 나빠짐. cold·GC 쓰기가 NAND 쓰기의 약 89%라서 이미 많이 닳은 line이 계속 다시 쓰임. 그래서 **모두 EC 최저**로 정함.
- **WAF가 1시간 내내 오르는 이유**: 모델에서는 쓰인 LBA의 비율이 100GiB 58% → 700GiB 98%로 늘어남 (시드 1개). 6.7절의 추정(유효 데이터가 계속 쌓임)과 맞음.

**hotcold3에 하나씩 더했을 때의 예측 (누적 WAF)**:

| 추가할 것 | 700GiB | 1400GiB |
|---|---|---|
| (기준) hotcold3 | 3.67 | 5.27 |
| EC를 hot/cold 판별에 추가 (옛 line의 EC가 평균±2 이상이면 N을 1 조정) | 3.67 | 5.27 |
| GC 데이터를 별도 write pointer로 | 3.65 | 5.25 |
| GC 데이터를 `wcnt`로 2단계 분리 | 3.47 (−6%) | 5.12 (−3%) |
| **A. Cost-Benefit victim 선택** | **2.99 (−19%)** | 4.81 (−9%) |
| **B. SepBIT 방식 6개 그룹** (빈도 대신 쓰기 간격으로 분류) | 3.36 (−8%) | 4.84 (−8%) |
| A + B | 2.98 (−19%) | 4.63 (−12%) |

- EC를 판별에 넣는 것은 효과가 없음. hotcold3가 EC를 고르게 만들어서 판별에 쓸 차이가 남지 않음.
- A는 초반 효과가 큼: 1400GiB 부근의 구간 WAF는 hotcold3와 같음(약 6.9). B는 그때도 약 8% 낮음. baseline에 A만 넣으면 4.90 → 4.89로 효과가 거의 없음 (분리와 함께 써야 함).
- CAT(Cost-Benefit 점수에 erase 횟수를 더함)도 WAF는 A와 같음.

### 6.13 참고 논문 (12/20)

서지와 요지만 검색으로 확인함. **본문의 수치나 공식을 인용하려면 원문 확인이 필요함.**

| 논문 | 쓸 곳 |
|---|---|
| Kawaguchi 외, [A Flash-Memory Based File System](https://www.usenix.org/conference/usenix-1995-technical-conference/flash-memory-based-file-system), USENIX 1995 | Cost-Benefit victim 선택 (A) |
| Chiang & Chang, [Cleaning Policies in Mobile Computers Using Flash Memory](https://ir.lib.nycu.edu.tw/bitstream/11536/30980/1/000083206200006.pdf), JSS 1999 | CAT: 비용, 나이, erase 횟수로 victim 선택 + hot/cold 분리 |
| Wang 외, [SepBIT](https://www.usenix.org/conference/fast22/presentation/wang), FAST 2022 | 무효화 시점 추정으로 분리 (B) |
| Park & Du, [Hot Data Identification ... Multiple Bloom Filters](https://www.crss.ucsc.edu/pub/park-msst11.html), MSST 2011 | 빈도와 최근성을 함께 봐야 함 → `wcnt` + 감쇠의 근거 |
| Stoica & Ailamaki, [Improving Flash Write Performance by Using Update Frequency](https://infoscience.epfl.ch/record/210640), VLDB 2013 | 갱신 빈도로 나누는 것의 이론적 근거 |
| Jiao 외, [Wear Leveling in SSDs Considered Harmful](https://par.nsf.gov/biblio/10374261), HotStorage 2022 | 마모 균등화가 WAF를 늘릴 수 있다는 지적. hotcold3는 추가 복사가 없어 WAF가 늘지 않음 |

## 7. 과제 요구사항과 현재 상태

선배 과제 PDF의 요구사항. 원본 PDF는 이 저장소에 없고, 11/12 다른 세션에서 PDF 이미지를 보고 정리한 내용을 옮긴 것이라 문구가 원문과 다를 수 있음.

| 요구사항 | 상태 (11/17) | 상태 (11/25) | 상태 (12/20) |
|---|---|---|---|
| 1) **라인 재설계** | 일부. `hot_wp`만 추가함. `struct line`, free line 선택, GC는 그대로 | 변화 없음 | **됨.** hot 전용 write pointer + erase가 적은 free line 우선 선택 (hotcold3, 6.11) |
| 2) **hot/cold 판단**: 일정 시간 동안의 LBA 요청 빈도 + 블록 erase 횟수 | 안 됨. hotcold1은 "이미 매핑된 LPN = hot" 규칙이라 빈도도 erase 횟수도 쓰지 않음 | **일부.** 빈도 판단은 hotcold2로 구현·측정함 (6.5~6.7). erase 횟수는 아직 안 씀 | **일부.** 빈도는 됨 (N=4). erase 횟수는 판단이 아니라 **line 선택**에 씀. 이것으로 충분한지 선배 확인 필요. "일정 시간"은 호스트 쓰기 12GiB(노출 용량 1/4)마다 감쇠하는 방식 |
| 3) **WAF 계산 기능 추가** | 됨. `exp/baseline`의 카운터, 스냅샷, `STATS` 주기 출력 | 됨 | 됨. line별 erase 횟수 통계도 추가함 (6.11) |
| 시나리오 1 (분리 미적용) vs 시나리오 2 (분리 적용) | 1 = `exp/baseline` 측정 완료. 2는 hotcold1로 로컬 1회만 측정 | **됨.** 서버에서 통제 조건(−27%)과 과제 job 그대로(같은 양에서 −23%) 비교 (6.8) | 됨. 같은 700GiB에서 4.90 → 3.68 (−25%), 최대 erase 횟수 58 → 41 (−29%) (6.11) |
| 시각화: WAF 비교 그래프와 결과 분석 | 안 됨. 선배 답변대로 시간에 따른 꺾은선 그래프로 할 예정 | **일부.** `plot_waf.py`로 과제 job 그래프를 그림 (x = 호스트 쓰기 양). 통제 실험 그래프는 서버 `femu.log`를 받아 와야 함 | **됨** (hotcold3 기준). `waf_hotcold3`, `ec_hotcold3` (6.11). 버전이 더 생기면 다시 그림 |

- 과제의 주제는 "수명 극대화"임.
- **선배에게 확인할 것** (12/20 현재 답변 기록 없음, 지금은 (b)로 구현함): erase 횟수를 (a) hot/cold **판단**에 쓰는지(자주 지워지는 블록에 있던 데이터를 hot으로 봄), (b) **배치**에 쓰는지(hot 데이터는 erase가 적은 line에 둠). 9.0.1에서 `nand_block.erase_cnt`는 증가만 하고 어디서도 읽지 않음 (ftl.c:614).

다음 방향 (11/17 계획 → 11/25 상태):
- ~~**hotcold2 (빈도 기반 판단)**: 계획~~ → 11/21 구현 (`ba8081bcd`, N=2, window = 노출 용량 1/4). ~~남은 것: N = 4, 8, 16 비교, 같은 조건의 hotcold1과 비교해 효과 원인 나누기~~ → 12/09 완료 (6.9·6.10).
- **라인 재설계 후보**: ~~free line을 고를 때 erase 횟수가 적은 line 우선, 블록별 erase 횟수 분포 측정~~ → 12/20 완료 (6.11). GC가 옮기는 데이터를 별도 write pointer로 분리하는 것은 예측상 효과가 1% 이하라 우선순위를 낮춤 (6.12).
- **hotcold4 후보 (12/20)**: Cost-Benefit 또는 CAT victim 선택 (`select_victim_line()`). GC threshold 75는 그대로 둠. 그다음 후보는 SepBIT 방식 분리 (6.12).
- **안정 상태 확인** (남음): 1시간으로는 hotcold 버전의 구간 WAF가 계속 오름. `RUNTIME`을 늘려서 확인.
- ~~**시간에 따른 WAF 그래프**: 스크립트는 아직 없음~~ → 11/25 `plot_waf.py` (x축 = 호스트 쓰기 양. 시간 기준 실행은 버전마다 쓴 양이 달라서 시간 축은 공정하지 않음, 6.7).
