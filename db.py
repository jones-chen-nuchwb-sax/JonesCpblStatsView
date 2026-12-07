"""SQLAlchemy 資料表定義。

為什麼切成這幾張表：
  - players：球員「是誰」（姓名、球隊、守備位置），與成績無關，一人一列。
    打者表與投手表都參照它，姓名或球隊修正時只要改一處。
  - batting_season / pitching_season：打擊與投球是兩組完全不同的累積數據。
    若合成一張寬表，投手會有一整排空的打擊欄、打者會有一整排空的投球欄；
    分開存則每張表的每一欄對每一列都有意義，也方便各自加索引、各自排行。
    主鍵為 (player_id, season)，同一球員同一球季只有一列，重複執行抓取時做 upsert。
    球隊記在每季成績列上（team），因為球員會轉隊；players.team 只是「最近一季所屬球隊」，方便列表篩選。
  - team_season：每隊每季的出賽數，用來算規定打席／規定投球局數（球隊出賽數 × 3.1 / × 1.0）。
    同一季各隊出賽數可能不同（例：1999 年 91~94 場）。它不能從上面兩張表推回來：
    季中轉隊的球員在 pitching_season 合併成一列，他的先發數會全部算到同一隊，該隊出賽數就會失真，
    所以在合併前、由原始資料算好另外存。它同樣是原始累積數，不是進階數據。

原則：資料表只存「原始累積數」（PA、H、ER…），不存 AVG、ERA 等進階數據。
  進階數據全部是累積數的函數，存進去只會多出「原始數字改了、比率沒跟著改」的不一致風險；
  而且 FIP 這類指標依賴全聯盟資料，任何一位球員的數據更新都會改變所有投手的值。
  因此一律由 metrics.py 在查詢時即時計算。
"""

from __future__ import annotations

from pathlib import Path

from sqlalchemy import ForeignKey, Integer, String, create_engine
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker

DB_PATH = Path(__file__).parent / "cpbl.db"
engine = create_engine(f"sqlite:///{DB_PATH}")
SessionLocal = sessionmaker(bind=engine)


class Base(DeclarativeBase):
    pass


class Player(Base):
    __tablename__ = "players"

    player_id: Mapped[str] = mapped_column(String, primary_key=True)  # 官網 acnt，例：0000002707
    name: Mapped[str] = mapped_column(String, nullable=False)
    team: Mapped[str] = mapped_column(String, nullable=False, index=True)  # 最近一季所屬球隊
    position: Mapped[str] = mapped_column(String, nullable=False, index=True)


class BattingSeason(Base):
    __tablename__ = "batting_season"

    player_id: Mapped[str] = mapped_column(ForeignKey("players.player_id"), primary_key=True)
    season: Mapped[int] = mapped_column(Integer, primary_key=True)
    # 當季所屬球隊（官網當年隊名）。季中轉隊者取打席數較多的一隊
    team: Mapped[str] = mapped_column(String, nullable=False, index=True)
    G: Mapped[int] = mapped_column(Integer)
    PA: Mapped[int] = mapped_column(Integer)
    AB: Mapped[int] = mapped_column(Integer)
    H: Mapped[int] = mapped_column(Integer)
    B2: Mapped[int] = mapped_column("2B", Integer)  # Python 屬性不能以數字開頭，欄位名仍為 2B
    B3: Mapped[int] = mapped_column("3B", Integer)
    HR: Mapped[int] = mapped_column(Integer)
    BB: Mapped[int] = mapped_column(Integer)
    HBP: Mapped[int] = mapped_column(Integer)
    SO: Mapped[int] = mapped_column(Integer)
    SF: Mapped[int] = mapped_column(Integer)
    SB: Mapped[int] = mapped_column(Integer)


class TeamSeason(Base):
    __tablename__ = "team_season"

    season: Mapped[int] = mapped_column(Integer, primary_key=True)
    team: Mapped[str] = mapped_column(String, primary_key=True)  # 官網當年隊名，與成績表的 team 一致
    # 出賽數 = 該隊投手先發數加總（每場比賽每隊恰有一位先發投手）
    G: Mapped[int] = mapped_column(Integer, nullable=False)


class PitchingSeason(Base):
    __tablename__ = "pitching_season"

    player_id: Mapped[str] = mapped_column(ForeignKey("players.player_id"), primary_key=True)
    season: Mapped[int] = mapped_column(Integer, primary_key=True)
    team: Mapped[str] = mapped_column(String, nullable=False, index=True)  # 同上，取面對打者數較多的一隊
    G: Mapped[int] = mapped_column(Integer)
    # 先發場次（team_season.G 即由各隊未合併前的先發數加總而來）
    GS: Mapped[int] = mapped_column(Integer)
    # 投球局數存成「出局數」整數（50.2 局 = 152 個出局）。
    # 官網的 50.2 不是十進位小數而是 50 又 2/3 局，存成浮點數會讓加總與計算出錯。
    IP_outs: Mapped[int] = mapped_column(Integer)
    H: Mapped[int] = mapped_column(Integer)
    ER: Mapped[int] = mapped_column(Integer)
    HR: Mapped[int] = mapped_column(Integer)
    BB: Mapped[int] = mapped_column(Integer)
    HBP: Mapped[int] = mapped_column(Integer)
    SO: Mapped[int] = mapped_column(Integer)
    BF: Mapped[int] = mapped_column(Integer)
    W: Mapped[int] = mapped_column(Integer)
    L: Mapped[int] = mapped_column(Integer)
    SV: Mapped[int] = mapped_column(Integer)


def init_db() -> None:
    Base.metadata.create_all(engine)
