import numpy as np
import matplotlib.pyplot as plt
import matplotlib.ticker as ticker
import allantools

y = np.loadtxt("readings.csv", delimiter=",", usecols=1, skiprows=1)
y_avg = np.loadtxt("readings_averaged.csv", delimiter=",", usecols=1, skiprows=1)
y_nopo = np.loadtxt("readings_averaged_no_poweroff.csv", delimiter=",", usecols=1, skiprows=1)
y_noavg_nopo = np.loadtxt("readings_noavg_no_poweroff.csv", delimiter=",", usecols=1, skiprows=1)
y_offset = np.loadtxt("readings_newoffset.csv", delimiter=",", usecols=3, skiprows=1)
y_norecal = np.loadtxt("readings_norecal.csv", delimiter=",", usecols=1, skiprows=1)

print(y, y_offset)
rate = 1/60                      # Hz
tau0 = 1/rate
m_list = np.concat((np.arange(1, 20), np.arange(40, 100, 20))) # how many samples you average
taus_wanted = m_list * tau0      

taus, adev, adev_err, n = allantools.oadev(
    y,
    rate=rate,
    data_type="freq",    # treats data as averaged values, matching the formula I gave
    taus=taus_wanted, 
)

ataus, aadev, aadev_err, an = allantools.oadev(
    y_avg,
    rate=rate,
    data_type="freq",    # treats data as averaged values, matching the formula I gave
    taus=taus_wanted, 
)
btaus, badev, badev_err, bn = allantools.oadev(
    y_nopo,
    rate=rate,
    data_type="freq",    # treats data as averaged values, matching the formula I gave
    taus=taus_wanted, 
)

ctaus, cadev, cadev_err, cn = allantools.oadev(
    y_noavg_nopo,
    rate=rate,
    data_type="freq",    # treats data as averaged values, matching the formula I gave
    taus=taus_wanted, 
)

otaus, oadev, oadev_err, on = allantools.oadev(
    y_offset,
    rate=rate,
    data_type="freq",    # treats data as averaged values, matching the formula I gave
    taus=taus_wanted, 
)

rtaus, radev, radev_err, rn = allantools.oadev(
    y_norecal,
    rate=rate,
    data_type="freq",    # treats data as averaged values, matching the formula I gave
    taus=taus_wanted, 
)

print(oadev)
white_pred = adev[0] / np.sqrt(m_list)   # what pure white noise would give
white_nopo_pred = badev[0]  / np.sqrt(m_list) 

for m, t, a, e, w in zip(m_list, taus, adev, adev_err, white_pred):
        print(f"m={m:3d}  tau={t:6.0f} s  ADEV={a:6.1f} ± {e:4.1f}   white-noise prediction={w:6.1f}")

fig, ax = plt.subplots()
ax.plot(taus, white_pred, '--', color='gray', label=r'wn pred')
ax.plot(taus, white_nopo_pred, '--', color='gray', label=r'wn pred no poweroff')
ax.errorbar(taus, adev, yerr=adev_err, fmt="o-b", capsize=3, label='raw, poweroff')
ax.errorbar(ataus, aadev, yerr=aadev_err, fmt="o-g", capsize=3, label='avg(10), poweroff')
ax.errorbar(btaus, badev, yerr=badev_err, fmt="o-r", capsize=3, label='raw, no poweroff')
ax.errorbar(ctaus, cadev, yerr=cadev_err, fmt="o-y", capsize=3, label='avg(10), no poweroff')
ax.errorbar(otaus, oadev, yerr=oadev_err, fmt="o-k", capsize=3, label='new with read offset')
ax.errorbar(rtaus, radev, yerr=radev_err, fmt="o--y", capsize=3, label='no recal')
ax.set_xscale("log")
ax.set_yscale("log")
ax.set_xlabel("τ (s)")
ax.set_ylabel("Allan deviation (ADC counts)")
secax = ax.secondary_xaxis('top', functions=(lambda tau: tau/tau0, lambda m: m*tau0))
secax.set_xlabel('Samples Averaged')
ax.grid(True, which="both", alpha=0.3)
plt.legend()
plt.show()

