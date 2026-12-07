"""旧测试命令兼容入口，统一验证新的时间维度实现。"""
from tools.test_time_dimension import TimeDimensionTests, HeatAggregationTests

if __name__ == "__main__":
    import unittest
    unittest.main(verbosity=2)
