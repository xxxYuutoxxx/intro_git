#!/usr/bin/env python3
"""
混載パレタイズ積付計算
Mixed Carton Palletizing Calculator

機能:
  - 複数種類の段ボールケースを1枚のパレットに最適配置
  - 重量制限・高さ制限を考慮
  - 下重上軽ルール (重い箱を下段に配置)
  - 箱の90度回転 (W/D 入れ替え) に対応
  - 複数パレットへの自動分割
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional, Tuple


# ---------------------------------------------------------------------------
# データクラス
# ---------------------------------------------------------------------------

@dataclass
class CartonSpec:
    """段ボールケースの仕様"""
    name: str
    width: float    # 幅  (mm) ─ X方向
    depth: float    # 奥行 (mm) ─ Y方向
    height: float   # 高さ (mm) ─ Z方向
    weight: float   # 重量 (kg)
    quantity: int   # 数量 (個)


@dataclass
class Placement:
    """パレット上の1箱の配置情報"""
    carton: CartonSpec
    x: float        # 左端 X座標 (mm)
    y: float        # 手前端 Y座標 (mm)
    z: float        # 底面 Z座標 (mm)
    rotated: bool   # True = W/D を 90度入れ替え

    @property
    def actual_width(self) -> float:
        """配置後の実効幅 (X)"""
        return self.carton.depth if self.rotated else self.carton.width

    @property
    def actual_depth(self) -> float:
        """配置後の実効奥行 (Y)"""
        return self.carton.width if self.rotated else self.carton.depth

    @property
    def top_z(self) -> float:
        """箱の頂面Z座標"""
        return self.z + self.carton.height


@dataclass
class PalletResult:
    """パレット1枚分の積付結果"""
    pallet_id: int
    pallet_width: float
    pallet_depth: float
    max_height: float
    max_weight: float
    placements: List[Placement] = field(default_factory=list)
    skipped: List[CartonSpec] = field(default_factory=list)

    @property
    def total_weight(self) -> float:
        return sum(p.carton.weight for p in self.placements)

    @property
    def current_height(self) -> float:
        if not self.placements:
            return 0.0
        return max(p.top_z for p in self.placements)

    @property
    def carton_count(self) -> int:
        return len(self.placements)

    @property
    def utilization_weight(self) -> float:
        """重量充填率 (%)"""
        return self.total_weight / self.max_weight * 100 if self.max_weight > 0 else 0.0

    @property
    def utilization_height(self) -> float:
        """高さ充填率 (%)"""
        return self.current_height / self.max_height * 100 if self.max_height > 0 else 0.0


# ---------------------------------------------------------------------------
# 2D 棚詰めアルゴリズム (Shelf First-Fit)
# ---------------------------------------------------------------------------

class ShelfPacker:
    """
    パレット平面上の2D配置を管理するクラス。
    Shelf First-Fit アルゴリズムを使用。

    ・Y方向に「棚」を積み上げ、各棚の中ではX方向に箱を並べる。
    ・棚の奥行きは最初に置いた箱の奥行きで確定。
    ・後続の箱は棚奥行き以下であれば同じ棚に置ける。
    """

    def __init__(self, pallet_width: float, pallet_depth: float) -> None:
        self.pallet_width = pallet_width
        self.pallet_depth = pallet_depth
        # 棚リスト: {'y': 棚の手前Y, 'depth': 棚奥行き, 'used_x': 使用済みX幅}
        self._shelves: List[dict] = []

    @property
    def used_depth(self) -> float:
        return sum(s["depth"] for s in self._shelves)

    def place(self, w: float, d: float) -> Optional[Tuple[float, float]]:
        """
        幅 w, 奥行き d の箱を配置できる (x, y) を返す。
        配置できない場合は None。成功時は内部状態を更新する。
        """
        # 既存の棚に収まるか試みる
        for shelf in self._shelves:
            if shelf["used_x"] + w <= self.pallet_width and d <= shelf["depth"]:
                x = shelf["used_x"]
                y = shelf["y"]
                shelf["used_x"] += w
                return (x, y)

        # 新しい棚を追加
        new_y = self.used_depth
        if new_y + d <= self.pallet_depth:
            self._shelves.append({"y": new_y, "depth": d, "used_x": w})
            return (0.0, new_y)

        return None


# ---------------------------------------------------------------------------
# 積付計算エンジン
# ---------------------------------------------------------------------------

class MixedCartonPalletizer:
    """
    混載パレタイズ計算エンジン。

    アルゴリズム概要:
      1. 全箱を重量降順に並べ替え (下重上軽)
      2. 現在レイヤーの ShelfPacker で 2D 配置を試みる
      3. 2D 空間が満杯 → 新レイヤーを開始
      4. 高さ制限超過 → 新パレットに移行
      5. 重量制限超過 → 新パレットに移行
    """

    def __init__(
        self,
        pallet_width: float,
        pallet_depth: float,
        max_height: float,
        max_weight: float,
    ) -> None:
        self.pallet_width = pallet_width
        self.pallet_depth = pallet_depth
        self.max_height = max_height
        self.max_weight = max_weight

    # ------------------------------------------------------------------
    # 公開メソッド
    # ------------------------------------------------------------------

    def calculate(self, carton_specs: List[CartonSpec]) -> List[PalletResult]:
        """
        積付計算を実行し、パレットごとの結果リストを返す。

        Args:
            carton_specs: 積み付ける段ボールケースの仕様リスト

        Returns:
            PalletResult のリスト (パレット番号順)
        """
        # 全箱を展開して重量降順ソート (下重上軽)
        boxes: List[CartonSpec] = []
        for spec in carton_specs:
            for _ in range(spec.quantity):
                boxes.append(spec)
        boxes.sort(key=lambda b: b.weight, reverse=True)

        pallets: List[PalletResult] = []
        pallet = self._new_pallet(1)
        pallets.append(pallet)

        layer_z: float = 0.0       # 現在レイヤーの底面Z座標
        layer_max_h: float = 0.0   # 現在レイヤーの最大高さ
        shelf = ShelfPacker(self.pallet_width, self.pallet_depth)

        for box in boxes:
            # パレットに乗らないサイズの箱は除外
            if not self._fits_on_empty_pallet(box):
                pallet.skipped.append(box)
                continue

            placed = False
            max_attempts = len(pallets) + 2  # 無限ループ防止
            attempts = 0

            while not placed and attempts < max_attempts:
                attempts += 1

                # ── 重量制限チェック ──────────────────────────────────
                if pallet.total_weight + box.weight > self.max_weight:
                    pallet, layer_z, layer_max_h, shelf = self._next_pallet(pallets)
                    max_attempts += 1
                    continue

                # ── 高さ制限チェック ──────────────────────────────────
                # この箱を現在レイヤーに置くとレイヤー高さが増える場合
                if box.height > layer_max_h:
                    if layer_z + box.height > self.max_height:
                        # 新レイヤーまたは新パレットへ
                        pallet, layer_z, layer_max_h, shelf = \
                            self._next_layer_or_pallet(
                                pallet, pallets, layer_z, layer_max_h, box.height
                            )
                        max_attempts += 1
                        continue

                # ── 2D 配置を試みる ───────────────────────────────────
                pos = shelf.place(box.width, box.depth)
                rotated = False

                if pos is None:
                    # 90度回転して再試行
                    pos = shelf.place(box.depth, box.width)
                    rotated = True

                if pos is not None:
                    # 配置成功
                    if box.height > layer_max_h:
                        layer_max_h = box.height
                    pallet.placements.append(
                        Placement(box, pos[0], pos[1], layer_z, rotated)
                    )
                    placed = True
                else:
                    # 2D 空間が満杯 → 新レイヤーへ
                    pallet, layer_z, layer_max_h, shelf = \
                        self._next_layer_or_pallet(
                            pallet, pallets, layer_z, layer_max_h, box.height
                        )
                    max_attempts += 1

            if not placed:
                pallet.skipped.append(box)

        return pallets

    # ------------------------------------------------------------------
    # 内部ヘルパー
    # ------------------------------------------------------------------

    def _new_pallet(self, pid: int) -> PalletResult:
        return PalletResult(
            pallet_id=pid,
            pallet_width=self.pallet_width,
            pallet_depth=self.pallet_depth,
            max_height=self.max_height,
            max_weight=self.max_weight,
        )

    def _next_pallet(
        self, pallets: List[PalletResult]
    ) -> Tuple[PalletResult, float, float, ShelfPacker]:
        """新しいパレットを追加して、レイヤー状態をリセットして返す"""
        pallet = self._new_pallet(len(pallets) + 1)
        pallets.append(pallet)
        return pallet, 0.0, 0.0, ShelfPacker(self.pallet_width, self.pallet_depth)

    def _next_layer_or_pallet(
        self,
        pallet: PalletResult,
        pallets: List[PalletResult],
        layer_z: float,
        layer_max_h: float,
        box_height: float,
    ) -> Tuple[PalletResult, float, float, ShelfPacker]:
        """
        新レイヤーを開始する。高さが足りなければ新パレットに移行する。
        """
        new_z = layer_z + layer_max_h
        if new_z + box_height <= self.max_height:
            # 新レイヤー (同一パレット)
            return pallet, new_z, 0.0, ShelfPacker(self.pallet_width, self.pallet_depth)
        else:
            # 新パレット
            return self._next_pallet(pallets)

    def _fits_on_empty_pallet(self, box: CartonSpec) -> bool:
        """箱が空のパレットに (回転含め) 物理的に乗るか確認"""
        fits_2d = (
            (box.width <= self.pallet_width and box.depth <= self.pallet_depth)
            or (box.depth <= self.pallet_width and box.width <= self.pallet_depth)
        )
        fits_h = box.height <= self.max_height
        fits_w = box.weight <= self.max_weight
        return fits_2d and fits_h and fits_w


# ---------------------------------------------------------------------------
# 結果表示
# ---------------------------------------------------------------------------

def print_results(pallets: List[PalletResult]) -> None:
    """積付計算結果をコンソールに出力する"""
    print("=" * 65)
    print("  混載パレタイズ  積付計算結果")
    print("=" * 65)

    total_cartons = sum(p.carton_count for p in pallets)
    total_skipped = sum(len(p.skipped) for p in pallets)
    print(f"使用パレット数 : {len(pallets)} 枚")
    print(f"総配置ケース数 : {total_cartons} 個")
    if total_skipped:
        print(f"配置不可ケース : {total_skipped} 個  ※ サイズ/重量オーバー")
    print()

    for p in pallets:
        print(f"■ パレット #{p.pallet_id}")
        print(f"  ケース数   : {p.carton_count} 個")
        print(f"  総重量     : {p.total_weight:.1f} kg"
              f"  / {p.max_weight:.0f} kg"
              f"  ({p.utilization_weight:.1f}%)")
        print(f"  積付高さ   : {p.current_height:.0f} mm"
              f"  / {p.max_height:.0f} mm"
              f"  ({p.utilization_height:.1f}%)")

        # 品目別集計
        summary: dict = {}
        for pl in p.placements:
            summary[pl.carton.name] = summary.get(pl.carton.name, 0) + 1
        print("  品目別内訳 :")
        for name, cnt in sorted(summary.items()):
            print(f"    {name:15s}: {cnt:4d} 個")

        # 配置詳細 (先頭10件)
        print("  配置詳細 (先頭10件) :")
        print(f"    {'#':>3}  {'品名':15s}  {'X':>6}  {'Y':>6}  {'Z':>6}"
              f"  {'W':>5}  {'D':>5}  {'H':>5}  向き")
        for i, pl in enumerate(p.placements[:10], 1):
            rot = "回転" if pl.rotated else "正位"
            print(f"    {i:3d}  {pl.carton.name:15s}"
                  f"  {pl.x:6.0f}  {pl.y:6.0f}  {pl.z:6.0f}"
                  f"  {pl.actual_width:5.0f}  {pl.actual_depth:5.0f}"
                  f"  {pl.carton.height:5.0f}  {rot}")
        if len(p.placements) > 10:
            print(f"    ... 他 {len(p.placements) - 10} 件")

        if p.skipped:
            print("  配置不可 :")
            for s in p.skipped:
                print(f"    {s.name} (W{s.width}×D{s.depth}×H{s.height}, {s.weight}kg)")
        print()


# ---------------------------------------------------------------------------
# サンプル実行
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    # ── パレット仕様 ────────────────────────────────────────────────────
    PALLET_W = 1100    # 幅  (mm)
    PALLET_D = 1100    # 奥行 (mm)
    MAX_H    = 1800    # 最大積付高さ (mm)
    MAX_KG   = 1000.0  # 最大積載重量 (kg)

    # ── 段ボールケース仕様 ───────────────────────────────────────────────
    cartons = [
        CartonSpec("商品A", width=400, depth=300, height=200, weight=10.0, quantity=12),
        CartonSpec("商品B", width=500, depth=400, height=300, weight=15.0, quantity= 8),
        CartonSpec("商品C", width=300, depth=250, height=150, weight= 5.0, quantity=20),
        CartonSpec("商品D", width=600, depth=400, height=250, weight=20.0, quantity= 6),
    ]

    palletizer = MixedCartonPalletizer(PALLET_W, PALLET_D, MAX_H, MAX_KG)
    results = palletizer.calculate(cartons)
    print_results(results)
