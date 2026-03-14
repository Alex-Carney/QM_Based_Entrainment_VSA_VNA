# Alex features ideas


1) Cached baselines with continuous interpolation

Right now, store thru just records data at a specific frequency window,
and a frequency spacing. This means that if we try to subtract out new 
data that has a different spacing (or the store thru doesn't line up exactly)
then we might just get a failure to subtract the two arrays, or a mismatch
between the two arrays. 

To fix this, we should add a local cahce (nothing fancy like Redis, maybe just a local
csv, or a small sqllite db using Sqlalchemy for models as the ORM). 

This cache will STORE the existing store thru results FOR frequency ranges. Then,
to handle the "df" problem, we will use a polynomial filter smoothening (maybe SG filter) 
to interpolate so that the baseline is nearly continuous. Therefore, when we do store thru, we
aren't subtracting two arrays that might not line up, instead, we are subtracting off something 
continuous based on the frequencies we're measuring.

The best part of this is that if we change the frequency window to explore something else, store thru there,
and then come back to the original frequency, we don't lose the store thru data! Meaning we don't have to store
thru over and over again.

Then, we can allow the user to store thru again (set store thru again) which OVERWRITES the previous frequnecy window data
with the new one. 

This also means that the store thru data should be TIMESTAMPED. For any store thru data older than 1 day, we can emit a warning
in the console whenever the store thru data is used, with a warning emoji, yellow text.

2) Re-usable Analysis libraries

Taking experiments will always be under a folder like date_name. Analysis should have reusable, useful functions in a central
library that can be reused, and analysis can be simple scripts. Plotting will also be separate splits as well, using caches in csv
or in db in between as a pipeline. 

**Analysis library 1 -- Everything Allan**

Use Allantools library to create a FRACTIONAL frequency stability library. 

Importantly, I want this library to also fit the noise to a power law, and give me debug stuff to look at how those
outputs come out. Fitting the FREQUENCY stability to a full power law model! The full power model is based off of Rubiola's 
2011 frequency stability book, where we have coefficients for f^-n to f^+m. 

3) Upgraded VNA QUA code with newer QUA features

My basic VNA script from before did not use anything that QUA has added since. I have seen examples of two features in particular
that I really like. 

The first is a PROGRESS BAR (or at least some sort of progress tracker) that properly updates and I think connects directly to QUA.
This is extremely nice because it allows us to actually get a sense of how long FPGA code will take to run. This will also make it 
easy to integrate with off-FPGA code (such as loops written in Python that repeatedly call this)

Additionally, we need some sort of "timing" for each average individually, so that we can get the sampling time we need for Allan deviation.
Within a single frequency sweep, we need to record how long that takes. 