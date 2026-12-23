# 部署

一台裝有 Docker 的 Linux 主機就能跑整套服務，雲端或客戶機房都用同一份設定：

| 容器 | 內容 |
|---|---|
| `web` | Caddy：前端頁面、把 `/api` 轉給後端，並自動申請與更新 HTTPS 憑證 |
| `api` | FastAPI 後端（單一程序，非 root 執行） |
| `db` | PostgreSQL 17，不對外開放連接埠 |

## 第一次啟動

```bash
cp .env.example .env
openssl rand -hex 24          # 貼到 .env 的 POSTGRES_PASSWORD
docker compose up -d --build
docker compose logs api       # 找到 admin 的一次性密碼
```

預設只有這台機器自己能開 http://localhost:8080 。第一次啟動會放入模擬資料，第一次匯入真實資料時會先確認再清除。

`POSTGRES_PASSWORD` 只在第一次建立資料庫時生效，之後改 `.env` 不會改到資料庫的密碼。

## 開放給其他人使用

1. 把網域的 DNS 指到這台主機，並開放防火牆的 80 與 443。
2. 在 `.env` 取消註解並填好 `SITE_ADDRESS`、`BIND_ADDRESS`、`HTTP_PORT`、`HTTPS_PORT`。
3. `docker compose up -d`，憑證會自動申請。

不要在沒有 HTTPS 的情況下把 `BIND_ADDRESS` 改成 `0.0.0.0`，否則密碼會以明碼傳送。客戶機房若無法從網際網路連入，需改用客戶提供的憑證（在 `frontend/Caddyfile` 加上 `tls 憑證檔 金鑰檔`）。

## 自動匯入與寄信

```bash
mkdir -p import && sudo chown 10001 import   # 後端以這個使用者執行，需要能搬移檔案
```

- 預設監看專案目錄下的 `import/`，可在 `.env` 用 `IMPORT_DIR` 改成別的路徑。放檔案的程式也要有這個資料夾的寫入權限。
- 寄信主機填在 `.env` 的 `EMS_SMTP_…`，修改後執行 `docker compose up -d`。
- 最後到「設定 → 自動匯入與通知」開啟，填收件人並寄測試信。
- `import/` 不在資料庫備份內；`done/` 裡的原始檔需要自行保存或清除。

## 更新版本

```bash
deploy/backup.sh
git pull
docker compose up -d --build
```

資料庫結構會在後端啟動時自動升級，既有資料會保留。升級失敗時後端不會啟動，用 `docker compose logs api` 看原因。

要退回舊版時，舊程式會拒絕使用較新的資料庫。請先切回舊版程式並重新建置，再用 `deploy/restore.sh` 還原升級前的備份。

## 備份與還原

```bash
deploy/backup.sh                           # 存到 backups/，保留最近 14 份
deploy/restore.sh backups/ems-....dump     # 會先要求輸入 restore 確認
```

- 建議用 cron 每天執行一次備份，指令範例在 `deploy/backup.sh` 開頭。
- 備份檔含客戶資料，且預設和資料庫在同一台主機。請另外複製一份到別的地方。
- 還原會先把備份載入另一個資料庫，成功後才取代現有的；備份之後輸入的資料會遺失。
- `docker compose down` 會保留資料，**`docker compose down -v` 會刪除資料庫**。

## 帳號救援

```bash
docker compose exec api python manage_users.py list
docker compose exec api python manage_users.py reset-password admin
```
