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
say -v Milena --data-format=LEI16@16000 -o .local/phrase.wav 'Выключи свет на кухне'
python3 scripts/demo_test.py --wav .local/phrase.wav
```

Тест создаёт новый дом на случайном порту loopback. Изначально кухонная лампа включена. Успех требует выключения лампы и непустого WAV-ответа 24 кГц. Голос подаётся из файла после программной активации. Для отдельной проверки микрофона и слова «Ёж» используйте режим voice. Для журнала SDK откройте .local/demo-stderr.log.

## Нативный движок Assist на iMac

```bash
# build-demo.sh собирает демо и адаптер в одном дереве CMake
./scripts/build-demo.sh
.local/tools/bin/python scripts/assist_test.py .local/phrase.wav --repeat 2
```

Тест выводит длительность STT, LLM с MCP и TTS в миллисекундах, включая загрузку соответствующей модели. Чередуются женский и мужской голоса. Для серии укажите большее значение --repeat. На Linux включите diagnostics для замеров RSS.

## Образ ARM64

Сборка использует Docker Buildx на внешней машине Linux x86_64 либо в Linux VM. Рабочий каталог — корень репозитория. Все стадии с командами компиляции исполняются на amd64. Используются aarch64-linux-gnu-g++, toolchain SDK linux_aarch64 и профиль llama.cpp cortex-a55. Для исполнения теста ARM64 на x86_64 требуется binfmt/QEMU.

```bash
docker buildx build --platform linux/arm64 -f addon/Dockerfile --load -t gigaedge:check .
docker image inspect gigaedge:check --format '{{.Os}}/{{.Architecture}}'
docker run --rm --entrypoint ldd gigaedge:check /opt/bin/gigaedge_worker
```

Версии зависимостей SDK определяет tools/scripts/download_dependencies.sh в закреплённом коммите. Снимок Debian и digest базового образа указаны в Dockerfile. Python-библиотеки перечислены в addon/requirements.txt. CI проверяет ELF и загрузку бинарника под эмуляцией перед публикацией по тегу. Успех этих проверок требует отдельного прогона на Green для подтверждения совместимости.

## Публикация

В рабочем дереве зарезервированный домен registry.invalid защищает от случайного скачивания чужого образа. После выбора репозитория GitHub выполните `python3 scripts/prepare-release.py OWNER/REPO`. Команда обновит image и repository.yaml. Сохраните изменения в Git. Создайте тег v с номером из addon/config.yaml, например v0.1.0, и отправьте его в выбранный репозиторий. Workflow соберёт и опубликует ghcr.io/owner/repo:0.1.0. Включите публичное чтение пакета и проверьте загрузку с чистого компьютера. Повторное использование тега с другим содержимым нарушает воспроизводимость отката.

При смене компьютера достаточно переносить историю этого репозитория. Артефакты сборки и модели восстанавливаются скриптами. Для изолированной машины заранее перенесите готовый образ или собранное демо и каталог моделей для соответствующей ОС/архитектуры.
