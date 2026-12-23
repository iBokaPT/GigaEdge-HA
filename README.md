# GigaEdge-HA · Гига Ёж

Русскоязычный голосовой помощник для локального управления Home Assistant. Первая площадка для запуска — виртуальный дом на iMac Intel с AVX2. Целевая площадка — Home Assistant Green с 4 ГиБ RAM. Текущие результаты, ограничения и состояние ARM64-сборки собраны в [STATUS.md](STATUS.md).

## Дополнение Home Assistant

Адрес репозитория для магазина дополнений — `https://github.com/iBokaPT/GigaEdge-HA`. ARM64-образ содержит русские речевые модели и LLM. Совместимость с физическим Green ожидает испытания. [Инструкция по установке](addon/DOCS.md) · [Релизы](https://github.com/iBokaPT/GigaEdge-HA/releases)

## Запуск на iMac

Из корня этого репозитория выполните:

```bash
./scripts/bootstrap-imac.sh
./scripts/build-demo.sh
./scripts/house.sh text
```

Откройте **http://127.0.0.1:8124/** и введите «выключи свет на кухне». Лампа кухни должна погаснуть. Для микрофона остановите демо сочетанием Ctrl-C, запустите `./scripts/house.sh voice` и скажите «Гига Ёж, включи свет на кухне». Отдельный режим `./scripts/house.sh house` открывает симулятор с ручным управлением.

Для подготовки нужны интернет, Xcode Command Line Tools и Python 3.9+. Скрипты размещают инструменты и модели в каталоге проекта. После сборки демо использует локальные модели и MCP на loopback. В будущей установке Assist общается с дополнением по внутренней сети HA.

Для внешней сборки образа Green на Intel iMac выполните `./scripts/build-arm64-imac.sh`. Этот скрипт собирает и испытывает linux/arm64 в выделенной локальной Linux VM. Для переноса исходников без удалённого репозитория выполните `git bundle create .local/GigaEdge-HA.bundle --all`, а на новом компьютере — `git clone GigaEdge-HA.bundle GigaEdge-HA`. Готовый Docker-образ уже содержит модели. Для демо на другом компьютере bootstrap-imac.sh загружает закреплённые версии весов.

## Материалы проекта

* [Архитектура и ограничения](docs/ARCHITECTURE.md)
* [Сборка, проверки и перенос на другой компьютер](docs/BUILD.md)
* [Установка релиза, настройки и откат](addon/DOCS.md)
* [План разработки и критерии приёмки](docs/ROADMAP.md)
* [Журнал результатов](STATUS.md) и [правила ведения проекта](AGENTS.md)

Исходники движка и веса предоставляют разработчики GigaEdge. Ревизии записаны в [locks](locks/), уведомления и лицензии моделей входят в локальный комплект. [GigaEdge SDK](https://github.com/salute-developers/giga-edge-sdk) · [Речевые модели](https://huggingface.co/ai-sage/GigaEdge-Models) · [GigaEdge LLM](https://huggingface.co/ai-sage/GigaEdge-LLM)
