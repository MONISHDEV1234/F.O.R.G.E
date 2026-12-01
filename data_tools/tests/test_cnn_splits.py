from pathlib import Path
import pytest
from data_tools.cnn_data import assert_file_disjoint, assert_window_disjoint, file_splits

def test_file_level_load_splits_assign_whole_files():
    files=[Path(f'{prefix}6{load}.mat') for prefix in ('N','I','O','B','IB','IO','OB') for load in ('00','02','04')]
    split=file_splits(files,train={'00'},validation={'02'},test={'04'},bearing='6')
    assert len(split['train'])==7 and len(split['validation'])==7 and len(split['test'])==7
    assert_file_disjoint(split)

def test_duplicate_source_file_in_train_and_test_fails():
    with pytest.raises(AssertionError,match='source files leak'):
        assert_file_disjoint({'train':[Path('N600.mat')],'validation':[],'test':[Path('N600.mat')]})

def test_duplicate_window_id_fails():
    train=[{'file':'N600.mat','indices':[0,1,2]}]; test=[{'file':'N600.mat','indices':[2,3]}]
    with pytest.raises(AssertionError,match='source files leak|window IDs leak'):
        assert_window_disjoint(train,test)
