# Series have no dataset priority: the source is a value dimension

Registry facts belong to a dataset, and dataset priority decides what readers see. Series do not work this way. When the source of a series matters, it is a value dimension of the ticker (e.g. `source=cen`), and the caller states it in every query. Points are far more numerous than registry facts, and choosing between sources point by point would cost a priority join on every read. Making the source explicit also keeps each series a single, unambiguous time series.
