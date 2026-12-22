import unittest,tempfile
from pathlib import Path
from ingest import load
from agents import analysis
import json
class CoreTests(unittest.TestCase):
    def test_lsv_interpolation_and_no_extrapolation(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);s=p/'A';s.mkdir();(s/'lsv.txt').write_text('Synthetic example\nLinear Sweep Voltammetry\nInstrument Model: CHI760E\nPotential/V, Current/A\n0.6, 0.001\n0.8, 0.003\n'); r,f=load(p);self.assertEqual(len(f),0);self.assertEqual(len(r),1)
            config=json.loads((Path(__file__).resolve().parents[1]/'config.json').read_text());m=analysis.run(r,config,p);self.assertAlmostEqual(m.iloc[0]['I_mA_at_0.7V'],2);self.assertIsNone(m.iloc[0]['I_mA_at_0.9V']);self.assertIn('BIN_PAIR_MISSING',m.iloc[0].qc_flags)
    def test_cv_segments(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp);s=p/'A';s.mkdir();(s/'cv.txt').write_text('date\nCyclic Voltammetry\nSegment = 2\nPotential/V, Current/A\n0, 0\n1, 1\n2, 2\n1, 1\n0, 0\n');r,f=load(p);self.assertFalse(f);self.assertEqual(r[0]['df'].segment.max(),2);self.assertEqual(len(r[0]['df']),5)

    def test_origin_prepare_xy_units_and_cv_cycles(self):
        import pandas as pd
        from origin_import import _prepare_xy

        cp_df = pd.DataFrame({'time_s': [0.0, 3600.0], 'potential_V': [1.2, 1.3]})
        x, y, xu, yu, xt, yt = _prepare_xy(cp_df, 'CP', cv_cycles=1)
        self.assertEqual(x, [0.0, 1.0])
        self.assertEqual(y, [1.2, 1.3])
        self.assertEqual((xu, yu), ('h', 'V'))

        lsv_df = pd.DataFrame({'potential_V': [0.5, 0.6], 'current_A': [0.001, 0.005]})
        x, y, xu, yu, xt, yt = _prepare_xy(lsv_df, 'LSV', cv_cycles=1)
        self.assertEqual(y, [1.0, 5.0])
        self.assertEqual((xu, yu), ('V', 'mA'))

        cv_df = pd.DataFrame({
            'potential_V': [0.1, 0.2, 0.3, 0.4],
            'current_A': [0.001, 0.002, 0.003, 0.004],
            'cycle': [1, 1, 2, 2],
        })
        x, y, xu, yu, xt, yt = _prepare_xy(cv_df, 'CV', cv_cycles=1)
        self.assertEqual(x, [0.3, 0.4])
        self.assertEqual(y, [3.0, 4.0])
if __name__=='__main__':unittest.main()
