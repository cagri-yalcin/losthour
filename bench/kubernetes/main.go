// The schedules of Kubernetes CronJobs, computed by the library that Kubernetes uses.
package main

import (
	"encoding/json"
	"os"
	"time"

	"github.com/robfig/cron/v3"
)

type question struct {
	Schedules []string
	Zone      string
	Start     int64
	End       int64
}

func main() {
	var q question
	check(json.NewDecoder(os.Stdin).Decode(&q))
	answers := make([][]int64, len(q.Schedules))
	for i, line := range q.Schedules {
		schedule, err := cron.ParseStandard("TZ=" + q.Zone + " " + line)
		check(err)
		answers[i] = []int64{}
		// One second earlier, because Next never returns the moment it was asked at.
		t := schedule.Next(time.Unix(q.Start-1, 0))
		for !t.IsZero() && t.Unix() < q.End {
			answers[i] = append(answers[i], t.Unix())
			t = schedule.Next(t)
		}
	}
	check(json.NewEncoder(os.Stdout).Encode(answers))
}

func check(err error) {
	if err != nil {
		os.Stderr.WriteString(err.Error() + "\n")
		os.Exit(1)
	}
}
