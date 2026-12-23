# Сборка и тестирование

## Демо

Клонируйте репозиторий в отдельный каталог. Для Intel iMac команды из README создают Python venv, загружают CMake 3.31.6, Ninja 1.11.1.4, Node 22.14.0 и зависимости страницы по package-lock SDK. Git загружает закреплённый SDK. Скрипт models.py выбирает только необходимые демо файлы и лицензии. Модель GGUF весит 90 568 288 байт. Альтернативный комплект весов Transformers не требуется.

Для повторной проверки без сети и теста встроенного симулятора:

```bash
python3 scripts/models.py --verify
(cd .local/src/giga-edge-sdk/example/offline_assistant/virtual_house && python3 -m unittest -q test_house)
.local/tools/bin/python -m unittest discover -s tests -v
```

После сборки нативного демо проверьте эффект команды и наличие синтеза:

```bash
python3 scripts/demo_test.py
./scripts/test-phrase.sh
python3 scripts/demo_test.py --wav .local/wake-command.wav --reply .local/reply.wav
```

Тест создаёт новый дом на случайном порту loopback. Изначально кухонная лампа включена. Успех требует выключения лампы и непустого WAV-ответа 24 кГц. В режиме WAV официальный spotter должен услышать слово активации в записи. Скрипт создаёт два файла: wake-command.wav со словами «Гига Ёж», паузой и командой для демо, а также phrase.wav с одной командой для Assist. Для короткого варианта используйте `./scripts/test-phrase.sh Ёж`. Режим voice предназначен для испытания с настоящим микрофоном. Журнал SDK находится в .local/demo-stderr.log.

## Нативный движок Assist на iMac

```bash
# build-demo.sh собирает демо и адаптер в одном дереве CMake
./scripts/build-demo.sh
.local/tools/bin/python scripts/assist_test.py .local/phrase.wav --repeat 2
```

Тест выводит длительность STT, LLM с MCP и TTS в миллисекундах, включая загрузку соответствующей модели. Чередуются женский и мужской голоса. Для серии укажите большее значение --repeat. На Linux включите diagnostics для замеров RSS.

### Проверка штатных клиентов Home Assistant

На Intel iMac окружение для HA Core отделено от окружения сервиса Wyoming. Для воспроизведения проверки протокола после сборки SDK выполните команды ниже. Сборка Python-пакетов из исходников на macOS может потребовать Rust. Тест использует временный каталог, loopback и тестовый движок.

```bash
.local/tools/bin/python -m pip install uv==0.14.0
export UV_CACHE_DIR="$PWD/.local/uv-cache" UV_PYTHON_INSTALL_DIR="$PWD/.local/python"
.local/tools/bin/uv venv --python 3.14.10 .local/ha-test
OPENSSL_DIR="$PWD/.local/src/giga-edge-sdk/build_macos_x64/install" OPENSSL_STATIC=1 \
  .local/tools/bin/uv pip sync --python .local/ha-test/bin/python locks/ha-test-imac.txt
.local/ha-test/bin/python tests/ha_core_check.py
.local/tools/bin/python scripts/assist_test.py .local/phrase.wav --ha-python .local/ha-test/bin/python
```

Последняя команда запускает настоящее распознавание через Wyoming-клиент HA Core, передаёт распознанный текст отдельной ConversationEntity и получает WAV штатным TTS-клиентом HA. Изменение лампы проверяется в симуляторе SDK. Живой сервер HA для этого теста не требуется.

## Образ ARM64

На Intel iMac без Docker Desktop из корня проекта запустите `./scripts/build-arm64-imac.sh`. Скрипт проверяет архив Lima 1.2.2, запускает выделенную Ubuntu x86_64, собирает образ, испытывает его без сети контейнера и переносит Docker-архив в .local. ВМ использует два vCPU, 5 ГиБ RAM и разреженный диск до 40 ГиБ. Общие каталоги хоста и переадресация SSH-агента отключены. Образ Ubuntu закреплён по дате и SHA-256 в docs/lima-imac.yaml. После завершения ВМ можно остановить командой `LIMA_HOME="$PWD/.local/lima" .local/lima-bin/bin/limactl stop build`.

Сборка использует Docker Buildx на внешней машине Linux x86_64 либо в Linux VM. Рабочий каталог — корень репозитория. Все стадии с командами компиляции исполняются на amd64. Используются aarch64-linux-gnu-g++, toolchain SDK linux_aarch64 и профиль llama.cpp cortex-a55. Для исполнения теста ARM64 на x86_64 требуется binfmt/QEMU.

```bash
docker buildx build --platform linux/arm64 -f addon/Dockerfile --load -t gigaedge:check .
docker image inspect gigaedge:check --format '{{.Os}}/{{.Architecture}}'
docker run --rm --entrypoint ldd gigaedge:check /opt/bin/gigaedge_worker
./scripts/check-image.sh gigaedge:check 480
```

Второй аргумент check-image.sh задаёт тайм-аут одного этапа в тесте. Под эмуляцией QEMU используется 480 с. Без аргумента проверяется штатное ограничение в 90 с. Сервис, который запускает Supervisor, всегда использует 90 с. При переносе готового образа на другой тестовый компьютер скопируйте .local/gigaedge-ha-0.1.0-arm64.tar.gz и сравните SHA-256 с журналом сборки. Команда `docker load -i gigaedge-ha-0.1.0-arm64.tar.gz` восстановит тег gigaedge-ha:0.1.0. Для Green используется публикация образа в GHCR и штатная установка через Supervisor.

Версии зависимостей SDK определяет tools/scripts/download_dependencies.sh в закреплённом коммите. Снимок Debian и digest базового образа указаны в Dockerfile. Python-библиотеки перечислены в addon/requirements.txt. CI проверяет ELF и загрузку бинарника под эмуляцией перед публикацией по тегу. Успех этих проверок требует отдельного прогона на Green для подтверждения совместимости.

## Публикация

В рабочем дереве зарезервированный домен registry.invalid защищает от случайного скачивания чужого образа. После выбора репозитория GitHub выполните `python3 scripts/prepare-release.py OWNER/REPO`. Команда обновит image и repository.yaml. Сохраните изменения в Git. Создайте тег v с номером из addon/config.yaml, например v0.1.0, и отправьте его в выбранный репозиторий. Workflow соберёт и опубликует ghcr.io/owner/repo:0.1.0. Включите публичное чтение пакета и проверьте загрузку с чистого компьютера. Повторное использование тега с другим содержимым нарушает воспроизводимость отката.

При смене компьютера достаточно переносить историю этого репозитория. Артефакты сборки и модели восстанавливаются скриптами. Для изолированной машины заранее перенесите готовый образ или собранное демо и каталог моделей для соответствующей ОС/архитектуры.
