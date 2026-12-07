# №14 зертханалық жұмыс: CI/CD және Continuous Testing

Есеп күні: 2026-12-07  
Жоба: CinemaIS  
Репозиторий: https://github.com/Ybuuc/cinemais  
Коммит: 63a681b1a8aa85cf959171ea6d935a60431392aa  
GitHub Actions run: https://github.com/Ybuuc/cinemais/actions/runs/47842677826

## Жұмыстың мақсаты

GitHub Actions pipeline-ына автоматтандырылған тестілеу мен статикалық талдауды қосу, coverage quality gate орнату және тест нәтижелері мен build артефактілерін сақтау.

## Қолданылған құралдар

- Python 3.12, Flask, SQLite
- Git және GitHub
- GitHub Actions
- pytest, pytest-cov
- Ruff және mypy

pytest-cov тәуелділігі requirements-dev.txt файлына қосылды. Workflow конфигурациясы .github/workflows/ci.yml файлында орналасқан. Workflow push, pull request және қолмен іске қосу кезінде жұмыс істейді.

## Pipeline кезеңдері

| Кезең | Әрекет |
|---|---|
| Build | Тәуелділіктерді орнату және compileall арқылы синтаксисті тексеру |
| Test | pytest, JUnit XML және coverage есептерін жасау |
| Static Analysis | Ruff lint және mypy типтік тексеруі |
| Quality Gate | Тесттер, статикалық талдау сәтті болып, coverage кемінде 70% болуы |
| Package | Gate-тен кейін release ZIP дайындап сақтау |

Pipeline логикасы:

    Git push / Pull Request
              |
              v
            Build
           /     \
          v       v
        Test    Static Analysis
          \       /
           v     v
        Quality Gate
              |
              v
       Release ZIP artifact
              |
              v
       Deploy-ге дайын пакет

Тірі серверге автоматты deploy жасалмады: hosting ортасы мен deploy құпиялары берілмеген. Workflow gate-тен өткен source ZIP пакетін дайындайды.

## Quality Gate және тест есебі

Coverage app.py және validators.py файлдары бойынша есептеліп, branch өлшемін қосады. Ең төменгі шек --cov-fail-under=70 параметрімен қойылды.

Нақты GitHub Actions нәтижесі:

| Тексеру | Нәтиже |
|---|---|
| Жалпы run | Success |
| Build | Сәтті; compileall өтті |
| Автотесттер | 276 passed, 27.28 секунд |
| Coverage | 70.96%; шек — 70% |
| Ruff | Сәтті |
| Mypy | Сәтті |
| Quality Gate | Сәтті |
| Release artifact | Source ZIP сәтті сақталды |

Толық run нәтижесі: https://github.com/Ybuuc/cinemais/actions/runs/47842677826

## Әдейі сәтсіз тест және түзету

Pipeline-ның failure жолын көрсету үшін уақытша тестке қате assertion енгізілді. Жергілікті pytest прогоны тестті құлатып, exit code 1 қайтарды. Демонстрациялық тест алынып тасталғаннан кейін толық жиынтық қайта орындалып, 276 тест өтті және coverage 70.96% болды.

Бұл GitHub Actions ішіндегі failed run болған жоқ: GitHub-қа жіберілген commit pipeline-ы бірден сәтті аяқталды. Әдейі енгізілген ақау тек жергілікті ортада көрсетілді және тұрақты test suite құрамында қалдырылмады.

## Артефакттар және хабарламалар

- test-reports: junit.xml, coverage.xml және HTML coverage есебі; 14 күн сақталады. Test job қате аяқталса да артефактіні жүктеу әрекеті орындалады.
- cinemais-release: quality gate-тен кейін дайындалған ZIP пакет; 30 күн сақталады.
- Сәтсіз workflow туралы хабарлама GitHub аккаунтының notification баптаулары мен репозиторийге жазылуына тәуелді. Арнайы webhook орнатылған жоқ.

## Қорытынды

CinemaIS жобасында Git → Build → Test → Analysis → Quality Gate → Artifact тізбегі GitHub Actions арқылы іске қосылды. 276 тест өтіп, coverage 70.96% болды; Ruff пен mypy тексерістері де сәтті аяқталды. Нәтижесінде quality gate release артефактісін жасауға рұқсат беріп, test report пен ZIP пакеті сақталды. Тірі ортаға орналастыру үшін hosting пен credentials баптауы бөлек қажет.
