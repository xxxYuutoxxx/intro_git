#!/usr/bin/env python3
"""
混載パレタイズ積付計算 - ユニットテスト
"""

import unittest
from mixed_carton_palletizer import (
    CartonSpec,
    MixedCartonPalletizer,
    Placement,
    PalletResult,
)


class TestSingleCartonType(unittest.TestCase):
    """単一品目のテスト"""

    def setUp(self):
        self.palletizer = MixedCartonPalletizer(
            pallet_width=1100,
            pallet_depth=1100,
            max_height=1800,
            max_weight=1000.0,
        )

    def test_single_box(self):
        """1箱のみ配置"""
        cartons = [CartonSpec("A", 400, 300, 200, 10.0, 1)]
        results = self.palletizer.calculate(cartons)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].carton_count, 1)
        pl = results[0].placements[0]
        self.assertEqual(pl.x, 0.0)
        self.assertEqual(pl.y, 0.0)
        self.assertEqual(pl.z, 0.0)

    def test_weight_limit_splits_to_two_pallets(self):
        """重量制限で2パレットに分割されること"""
        # 1箱50kg → 20箱 = 1000kg → ちょうど1パレット
        cartons = [CartonSpec("Heavy", 400, 300, 200, 50.0, 20)]
        results = self.palletizer.calculate(cartons)
        self.assertEqual(len(results), 1)
        self.assertAlmostEqual(results[0].total_weight, 1000.0)

        # 21箱 → 2パレット
        cartons = [CartonSpec("Heavy", 400, 300, 200, 50.0, 21)]
        results = self.palletizer.calculate(cartons)
        self.assertEqual(len(results), 2)

    def test_height_limit_splits_layers(self):
        """高さ制限で複数レイヤーに積まれること"""
        # 各箱高さ300mm → 1800mm / 300mm = 6層
        # 1層あたり: 1100//400 * 1100//300 = 2*3 = 6箱
        cartons = [CartonSpec("Tall", 400, 300, 300, 1.0, 100)]
        results = self.palletizer.calculate(cartons)
        # 合計高さが max_height 以内か確認
        for pallet in results:
            self.assertLessEqual(pallet.current_height, 1800.0 + 1e-6)

    def test_all_placements_within_pallet_bounds(self):
        """全配置がパレット範囲内に収まること"""
        cartons = [
            CartonSpec("A", 400, 300, 200, 5.0, 10),
            CartonSpec("B", 500, 400, 300, 8.0, 8),
        ]
        results = self.palletizer.calculate(cartons)
        for pallet in results:
            for pl in pallet.placements:
                self.assertGreaterEqual(pl.x, 0.0)
                self.assertGreaterEqual(pl.y, 0.0)
                self.assertLessEqual(pl.x + pl.actual_width, pallet.pallet_width + 1e-6)
                self.assertLessEqual(pl.y + pl.actual_depth, pallet.pallet_depth + 1e-6)


class TestMixedCartons(unittest.TestCase):
    """混載テスト"""

    def setUp(self):
        self.palletizer = MixedCartonPalletizer(
            pallet_width=1100,
            pallet_depth=1100,
            max_height=1800,
            max_weight=1000.0,
        )

    def test_total_carton_count(self):
        """全ケース数が保存されること"""
        cartons = [
            CartonSpec("A", 400, 300, 200, 10.0, 12),
            CartonSpec("B", 500, 400, 300, 15.0,  8),
            CartonSpec("C", 300, 250, 150,  5.0, 20),
            CartonSpec("D", 600, 400, 250, 20.0,  6),
        ]
        results = self.palletizer.calculate(cartons)
        total = sum(p.carton_count for p in results)
        skipped = sum(len(p.skipped) for p in results)
        self.assertEqual(total + skipped, 46)

    def test_heavier_boxes_placed_first(self):
        """重い箱が軽い箱より低いZ座標に配置されること"""
        cartons = [
            CartonSpec("Light", 400, 300, 200,  5.0, 5),
            CartonSpec("Heavy", 400, 300, 200, 20.0, 5),
        ]
        results = self.palletizer.calculate(cartons)
        heavy_placements = [
            pl for pallet in results for pl in pallet.placements
            if pl.carton.name == "Heavy"
        ]
        light_placements = [
            pl for pallet in results for pl in pallet.placements
            if pl.carton.name == "Light"
        ]
        if heavy_placements and light_placements:
            max_heavy_z = max(pl.z for pl in heavy_placements)
            min_light_z = min(pl.z for pl in light_placements)
            self.assertLessEqual(max_heavy_z, min_light_z + 1e-6)

    def test_weight_not_exceeded(self):
        """各パレットの重量が上限を超えないこと"""
        cartons = [
            CartonSpec("A", 300, 200, 150, 30.0, 50),
        ]
        results = self.palletizer.calculate(cartons)
        for pallet in results:
            self.assertLessEqual(pallet.total_weight, 1000.0 + 1e-6)

    def test_height_not_exceeded(self):
        """各パレットの積付高さが上限を超えないこと"""
        cartons = [
            CartonSpec("A", 300, 200, 150,  5.0, 50),
        ]
        results = self.palletizer.calculate(cartons)
        for pallet in results:
            self.assertLessEqual(pallet.current_height, 1800.0 + 1e-6)


class TestRotation(unittest.TestCase):
    """90度回転テスト"""

    def test_rotation_used_when_needed(self):
        """幅広の箱を回転して配置できること"""
        # 1100×1100パレット, 奥行き800の箱は正位置では入らないが回転すれば入る
        palletizer = MixedCartonPalletizer(1100, 1100, 1800, 1000)
        cartons = [CartonSpec("Wide", 400, 800, 200, 5.0, 2)]
        results = palletizer.calculate(cartons)
        total = sum(p.carton_count for p in results)
        self.assertEqual(total, 2)


class TestEdgeCases(unittest.TestCase):
    """エッジケーステスト"""

    def test_empty_input(self):
        """空入力でも正常終了すること"""
        palletizer = MixedCartonPalletizer(1100, 1100, 1800, 1000)
        results = palletizer.calculate([])
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].carton_count, 0)

    def test_oversized_box_skipped(self):
        """パレットを超える箱はスキップされること"""
        palletizer = MixedCartonPalletizer(1100, 1100, 1800, 1000)
        cartons = [
            CartonSpec("OK",  400, 300, 200,  5.0, 2),
            CartonSpec("NG", 1500, 300, 200,  5.0, 1),  # 幅オーバー
        ]
        results = palletizer.calculate(cartons)
        placed = sum(p.carton_count for p in results)
        skipped = sum(len(p.skipped) for p in results)
        self.assertEqual(placed, 2)
        self.assertEqual(skipped, 1)

    def test_exact_pallet_fill(self):
        """パレットにぴったり収まるケース"""
        # 550×550×900の箱を4つ → 1100×1100×900 にちょうど収まる
        palletizer = MixedCartonPalletizer(1100, 1100, 900, 1000)
        cartons = [CartonSpec("Square", 550, 550, 900, 10.0, 4)]
        results = palletizer.calculate(cartons)
        self.assertEqual(len(results), 1)
        self.assertEqual(results[0].carton_count, 4)
        self.assertAlmostEqual(results[0].current_height, 900.0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
