# Steam Artwork Saver

<p align="center">
  <img src="docs/icon.svg" width="104" alt="Steam Artwork Saver icon">
</p>

<p align="center">
  <strong>Save original Steam artwork and take full-screen screenshots on Steam Deck.</strong>
</p>

<p align="center">
  <a href="https://github.com/viorejll-ui/Steam-Artwork-Saver/raw/refs/heads/main/downloads/Steam_Artwork_Saver_v0.15.0.zip"><img src="https://img.shields.io/badge/DOWNLOAD-v0.15.0-238636?style=for-the-badge&logo=github&logoColor=white" alt="Download v0.15.0"></a>
</p>

<p align="center">Steam Deck · Decky Loader · MIT License · Experimental</p>

**[Download the installation ZIP — v0.15.0](https://github.com/viorejll-ui/Steam-Artwork-Saver/raw/refs/heads/main/downloads/Steam_Artwork_Saver_v0.15.0.zip)**

[English](#english) · [Русский](#русский) · [Report an issue](https://github.com/viorejll-ui/Steam-Artwork-Saver/issues)

---

## English

### What does it do?

- Saves the original full-size Steam Community artwork or screenshot, when available.
- Captures the entire screen in Gaming Mode (Gamescope) or Desktop Big Picture (KDE).
- Offers configurable controller shortcuts and manual capture.
- Saves images locally without overwriting existing files.

### Default controls

| Shortcut | Action |
| --- | --- |
| **L5 × 3** | Download the open Steam Community artwork |
| **R5 × 3** | Capture the entire screen |

Press and fully release the rear button three times in quick succession. Close the Decky menu first for a screenshot without the menu. Artwork downloading only works in supported Steam Community image views, not while a game is running.

### Installation

1. Install [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader) if needed.
2. **[Download Steam Artwork Saver v0.15.0 ZIP](https://github.com/viorejll-ui/Steam-Artwork-Saver/raw/refs/heads/main/downloads/Steam_Artwork_Saver_v0.15.0.zip)**. Do not extract it.
3. On Steam Deck, open Decky → Settings → General → enable Developer mode.
4. Go to Developer → Install Plugin from ZIP File and select the downloaded archive.
5. Open Steam Artwork Saver. Press **Проверить обе папки** (Check both folders) to check the output directories.

### Where are my images?

- Original artwork: `/home/deck/Pictures/Steam Artwork/`
- Full-screen screenshots: `/home/deck/Pictures/Steam Screenshots/`

### Compatibility and troubleshooting

This is an experimental, unofficial Decky Loader plugin. The v0.15.0 interface is currently in Russian; the instructions on this page are bilingual.

Desktop Big Picture capture support was added in this version. Real-device compatibility with the new capture method still needs confirmation. If you have a problem, include your SteamOS version, Decky version, whether you are in Gaming Mode or Desktop Big Picture, and the plugin's status message in a [GitHub issue](https://github.com/viorejll-ui/Steam-Artwork-Saver/issues). Do not share sensitive information.

---

## Русский

Плагин Decky Loader для сохранения оригинальных иллюстраций сообщества Steam и полноэкранных скриншотов на Steam Deck.

### Управление

| Комбинация | Действие |
| --- | --- |
| **L5 × 3** | Скачать открытую иллюстрацию Steam |
| **R5 × 3** | Сделать скриншот всего экрана |

Быстро нажмите заднюю кнопку три раза, полностью отпуская её между нажатиями. Для сохранения иллюстрации откройте её в полном размере. Для скриншота без меню Decky сначала закройте меню.

### Установка

1. Установите [Decky Loader](https://github.com/SteamDeckHomebrew/decky-loader), если его ещё нет.
2. **[Скачать ZIP v0.15.0](https://github.com/viorejll-ui/Steam-Artwork-Saver/raw/refs/heads/main/downloads/Steam_Artwork_Saver_v0.15.0.zip)** — распаковывать не нужно.
3. Откройте настройки Decky → General → Developer mode.
4. В разделе Developer выберите Install Plugin from ZIP File и укажите архив.
5. В меню плагина нажмите «Проверить обе папки».

### Папки сохранения

- Иллюстрации: `/home/deck/Pictures/Steam Artwork/`
- Скриншоты: `/home/deck/Pictures/Steam Screenshots/`

Плагин экспериментальный. Поддержка захвата экрана в Big Picture рабочего стола KDE добавлена в v0.15.0, но ещё требует проверки на реальном устройстве.

[Подробная инструкция и история изменений](docs/README-v0.15.0.md) · [Сообщить об ошибке](https://github.com/viorejll-ui/Steam-Artwork-Saver/issues)

---

## License

[MIT License](LICENSE). Independent community project; not affiliated with Valve or the Decky Loader maintainers.
