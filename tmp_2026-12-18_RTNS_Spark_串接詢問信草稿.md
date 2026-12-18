# 主旨：諮詢 Spark 平台串接 RTNS 設定（FX Desk Maker 權限、TMU SCSL / Trader 清單新增及 DBU / OBU 電文識別）

**您好：**

本行目前正進行外匯交易平台 **Spark** 與 **RTNS** 的串接專案，所有成交後的 FIX Message 預計統一路由至總行交易系統（Calypso）接收（沿用本行原有的 Destination TCID：測試環境為 **`SCSX`**、正式環境為 **`SCSB`**）。

針對以下三項業務情境與電文規格，請貴司協助確認並提供所需申請表單：

1. **總行 FX Desk 擔任 Maker（報價方）之接收權限確認：**  
   本行總行 FX Desk 預計在 Spark 平台上擔任 Maker，提供報價給本行海外分行及 TMU 點選成交。屆時 Spark 拋送至 RTNS 的電文中，總行承接交易員將依產品別直接帶入**現有的 FX Trader ID**（不另設新代碼）。  
   * 由於這批 FX 交易員原本已在貴司 RTNS 的 Trader 清單中，請問針對「總行 FX Desk 擔任 Maker（Sellside）」的 Spark 成交電文，本行現有的 RTNS ID（`SCSB` / 測試環境 `SCSX`）是否已可直接接收，或需請貴司在後台額外開啟 Sellside / Maker 的串接權限？

2. **TMU 新代碼 `SCSL` 路由與新增 TMU Trader 清單：**  
   針對本行 TMU 交易員透過 Spark 點選交易（擔任 Taker）的情境，Spark 端將以新的代碼 **`SCSL`** 作為來源代碼拋送至 RTNS，並希望最終仍透過本行原有的 Destination TCID（測試環境 **`SCSX`**、正式環境 **`SCSB`**）將 FIX 電文送進總行系統。  
   * 請協助確認 **`SCSL`** 在測試與正式環境的開通狀態、Spark 拋單授權，以及「來源 `SCSL` $\rightarrow$ 投遞至本行原有 Destination TCID（`SCSX` / `SCSB`）」的路由設定是否已完成？  
   * 目前本行 TMU 交易員尚未在 RTNS 的 Trader 清單中，請提供新增交易員的申請表單或流程，以利本行將 TMU Trader ID 註冊至 `SCSL` 名下，確保後續電文順利拋轉。

3. **TMU 交易之 DBU / OBU 屬性在 FIX 電文中的識別方式：**  
   Spark 平台端針對本行 TMU 的交易可區分為 **DBU** 與 **OBU**。為利總行 Calypso 系統在接收電文時自動判斷歸戶帳本，請協助確認：  
   * 當 Spark 將 TMU 交易拋送至 RTNS 後，貴司轉拋給本行的 FIX 電文（`35=8`）中，是否也會保留並帶出該筆交易為 DBU 或 OBU 的區分資訊？  
   * 若支援帶出，請問該資訊會映射在 FIX 電文的哪一個 Tag（例如 `Tag 1` Account、`Tag 448` / `Tag 452` PartyID 群組或其他欄位），以及實際顯示的欄位值格式為何？

煩請協助確認上述細節並提供相關申請表格，謝謝！