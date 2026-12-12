# A query states an operation for every dimension

A query must name one operation (filter, keep, reduce or pivot) for each of the ticker's dimensions, and leaving one out is an error. The obvious defaults would be to keep or to sum an unmentioned dimension, but both silently change the result when a dimension is added to a ticker later. An explicit operation per dimension makes every query's meaning stable and readable on its own.
