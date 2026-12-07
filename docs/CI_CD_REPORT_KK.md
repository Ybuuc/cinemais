# №14 зертханалық жұмыс: CI/CD және Continuous Testing

## Мақсаты

CinemaIS жобасында GitHub Actions арқылы build, automated testing, static analysis, coverage сапа қақпасы және артефакт сақтауды көрсету.

## Қолданылған орта

- Жоба: Python 3.12, Flask, SQLite
- CI платформасы: GitHub Actions
- Тест: pytest және pytest-cov
- Статикалық талдау: Ruff және mypy
- Coverage quality gate: кемінде 70%
- Workflow: .github/workflows/ci.yml

## Pipeline кезеңдері

| Кезең | Орындау шарты |
|---|---|
| Build | Python тәуелділіктерін орнату, compileall арқылы синтаксисті тексеру |
| Test | pytest; JUnit және coverage есептерін шығару |
| Static Analysis | Ruff lint және mypy типтерін тексеру |
| Quality Gate | Test, coverage ≥ 70%, Ruff және mypy job-тары сәтті болғанда ғана өтеді |
| Deploy дайындығы | Gate-тен кейін жоба ZIP артефактіне жиналып, 30 күн сақталады |

GitHub Actions pipeline сәтсіз болса, GitHub notification баптауларына сәйкес репозиторий watcher-леріне хабарлама жібере алады. Test report артефактісі сәтті не сәтсіз прогоннан кейін де 14 күн сақталады.

## Continuous Testing схемасы

    Git push / Pull Request
              |
              v
           Build
           /   \
          v     v
       Test   Static Analysis
          \     /
           v   v
        Quality Gate
              |
              v
      Release ZIP artifact
      (deploy-ге дайын пакет)

Тірі серверге автоматты deploy қосылмаған: сервер адресі, hosting ортасы және deploy құпиялары берілмеген. Pipeline gate-тен өткен пакет артефактісін дайындайды; нақты production deploy келесі конфигурация қадамын талап етеді.

## Орындау командалары

Windows PowerShell:

    python -m pip install -r requirements-dev.txt
    python -m compileall -q app.py validators.py tests
    New-Item -ItemType Directory -Force reports
    python -m pytest -v --junitxml=reports/junit.xml --cov=app --cov=validators --cov-branch --cov-report=term-missing --cov-report=xml:reports/coverage.xml --cov-report=html:reports/htmlcov --cov-fail-under=70
    python -m ruff check app.py validators.py tests
    python -m mypy

GitHub Actions workflow push (main/master), pull request және қолмен іске қосу кезінде орындалады.

## Нәтижелер

| Тексеру | Нәтиже |
|---|---|
| Baseline pytest | 276 passed |
| Baseline coverage (branch calculation өшірулі) | 73% |
| Final coverage (branch calculation қосулы) | 70.96% — 70% шегінен өтті |
| Ruff | Барлық тексерулер өтті |
| Mypy | 2 source file бойынша қате табылмады |
| Build compileall | Passed |
| GitHub-hosted pipeline | Remote GitHub repository әлі қосылмағандықтан орындалмады |

Coverage 70% quality gate baseline көрсеткішінен төмен емес және қолданыстағы код үшін орындалатын шек ретінде таңдалды. Мән coverage есебіндегі app.py және validators.py желілеріне қатысты; branch coverage есептеледі, бірақ шек жалпы line coverage-ке қойылған.

## Әдейі сәтсіз тест және түзету

CI failure механизмін жергілікті тексеру үшін уақытша қате assertion-тай тест қосылды. Күтілген сәтсіздік пайда болғанда workflow Test job және оған тәуелді Quality Gate/Release artifact job-тары өтпей, test report сақталады. Assertion алынып салынғаннан кейінгі таза прогон 276 тестті өткізді; branch есептеуімен coverage 70.96% болды. Уақытша failure тесті exit code 1 қайтарды. GitHub-hosted workflow push жасалмағандықтан іске қосылмады; уақытша failure жергілікті pytest прогонмен тексерілді. Тұрақты test suite-ке әдейі істен шығатын тест енгізілмейді.

## Артефакттар және хабарламалар

- test-reports: junit.xml, coverage.xml, HTML coverage; 14 күн.
- cinemais-release: deployment-ке дайын ZIP пакет; 30 күн.
- GitHub Actions прогон қорытындысы commit немесе pull request-ке байланады; failure notification GitHub пайдаланушысының хабарлама баптауларына тәуелді.

## Git репозиторийін дайындау

Жоба папкасы локал репозиторийге айналдырылды (main тармағы). GitHub-тағы қашықтағы repository URL берілмеген, сондықтан push жасалған жоқ. GitHub-қа жүктеу үшін бос repository құрып, оның URL-ын git remote add origin <URL> пәрменімен қосып, git add, git commit, git push -u origin main орындау қажет. Сонан соң Actions бетінен workflow run және artifact-тарды тексеруге болады.

## Қорытынды

CI/CD тізбегі Git өзгерісінен бастап build, test, static analysis және quality gate арқылы өтіп, deploy-ге дайын артефакт береді. Quality gate шарттарының бірі өтпесе, релиз артефактісі құрылмайды.
